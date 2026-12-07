import json
import argparse
import os
import sys
from datetime import date
from typing import Any
from pathlib import Path

from argon2 import PasswordHasher
from sqlalchemy import select

from app.core.config import get_settings
from app.core.email import normalize_email
from app.db.models import Policy, PolicySource, RateCardVersion, User
from app.db.session import create_session_factory
from app.retrieval.embeddings import EMBEDDING_IDENTITY, embed_texts
from app.services.ingestion import chunks_from_rendered_policy, render_policy_pdf, persist_policy_ingestion
from app.services.rate_cards import import_rate_card


def seed_demo(*, local_demo: bool = False) -> None:
    settings = get_settings()
    if local_demo:
        if settings.app_env != "development":
            raise SystemExit("The public demo credentials require APP_ENV=development")
        users = [
            {"email": email, "full_name": name, "role": role,
             "insurer_id": "clearpath-demo", "password": "password"}
            for email, name, role in (
                ("claim.user@example.com", "Demo Claimant", "claimant"),
                ("handler@example.com", "Demo Handler", "adjuster"),
                ("supervisor@example.com", "Demo Supervisor", "supervisor"),
            )
        ]
        policies = [{
            "policy_number": "SYN-CLEARPATH-DEMO",
            "vehicle_registration": "DEMO1234",
            "named_insured": "Demo Claimant",
            "insurer_id": "clearpath-demo",
            "effective_from": "2025-01-01",
            "effective_to": "2035-12-31",
        }]
    else:
        users = json.loads(os.environ.get("SEED_USERS_JSON", "[]"))
        policies = json.loads(os.environ.get("SEED_POLICIES_JSON", "[]"))
    if not users or not policies:
        raise SystemExit(
            "Set SEED_USERS_JSON and SEED_POLICIES_JSON with fictional demo records before seeding"
        )
    hasher = PasswordHasher()
    _, session_factory = create_session_factory(settings.database_url)
    with session_factory.begin() as db:
        for record in users:
            email = normalize_email(record["email"])
            if not local_demo and not email.endswith(".test"):
                raise SystemExit(
                    "Seed user email addresses must use the reserved .test domain"
                )
            if not local_demo and len(record["password"]) < 12:
                raise SystemExit(
                    "Synthetic seed passwords must contain at least 12 characters"
                )
            if record.get("role") not in {
                "claimant",
                "adjuster",
                "supervisor",
                "reference_admin",
            }:
                raise SystemExit("A seed user has an unsupported role")
            existing = db.scalar(select(User).where(User.email == email))
            if existing is None:
                db.add(
                    User(
                        email=email,
                        full_name=record["full_name"],
                        password_hash=hasher.hash(record["password"]),
                        role=record["role"],
                        insurer_id=record.get("insurer_id"),
                    )
                )
            elif local_demo:
                if existing.insurer_id != record["insurer_id"] or existing.role != record["role"]:
                    raise SystemExit(f"Demo email belongs to another account: {email}")
                existing.password_hash = hasher.hash(record["password"])
                existing.full_name = record["full_name"]
                existing.active = True
        for record in policies:
            if not record["policy_number"].startswith("SYN-"):
                raise SystemExit("Seed policy numbers must use the SYN- prefix")
            exists = db.scalar(
                select(Policy.id).where(
                    Policy.policy_number == record["policy_number"],
                    Policy.version == record.get("version", "1.0"),
                )
            )
            if not exists:
                policy: dict[str, Any] = dict(record)
                policy["effective_from"] = date.fromisoformat(policy["effective_from"])
                policy["effective_to"] = date.fromisoformat(policy["effective_to"])
                policy.setdefault("active", True)
                db.add(Policy(**policy))
    if local_demo:
        with session_factory.begin() as db:
            policy = db.scalars(select(Policy).where(
                Policy.policy_number == "SYN-CLEARPATH-DEMO",
                Policy.insurer_id == "clearpath-demo",
                Policy.version == "1.0",
            )).one()
            data = Path(__file__).resolve().parents[2] / "data"
            if not db.scalar(select(PolicySource.id).where(PolicySource.policy_id == policy.id).limit(1)):
                source = data / "policy_pack" / "SYNTHETIC_MOTOR_POLICY.md"
                source_text = source.read_text(encoding="utf-8").strip()
                rendered = render_policy_pdf(source_text)
                persist_policy_ingestion(
                    db, policy, source_name=source.name, source_text=source_text,
                    chunks=chunks_from_rendered_policy(rendered), embed=embed_texts,
                    embedding_model=EMBEDDING_IDENTITY, rendered=rendered,
                )
            if not db.scalar(select(RateCardVersion.id).where(RateCardVersion.active.is_(True))):
                supervisor_id = db.scalars(select(User.id).where(User.email == "supervisor@example.com")).one()
                rates = data / "repair_data" / "SYNTHETIC_REPAIR_RATE_CARD.csv"
                version = import_rate_card(
                    db, name="Clearpath demo", source_name=rates.name,
                    contents=rates.read_bytes(), actor_id=supervisor_id,
                )
                version.active = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-demo", action="store_true")
    args = parser.parse_args()
    try:
        seed_demo(local_demo=args.local_demo)
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        sys.exit(f"Invalid synthetic seed data: {type(exc).__name__}")
