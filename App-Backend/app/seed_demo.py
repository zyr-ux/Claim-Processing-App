import json
import os
import sys
from datetime import date

from argon2 import PasswordHasher
from sqlalchemy import select

from app.core.config import get_settings
from app.core.email import normalize_email
from app.db.models import Policy, User
from app.db.session import create_session_factory


def seed_demo() -> None:
    users = json.loads(os.environ.get("SEED_USERS_JSON", "[]"))
    policies = json.loads(os.environ.get("SEED_POLICIES_JSON", "[]"))
    if not users or not policies:
        raise SystemExit(
            "Set SEED_USERS_JSON and SEED_POLICIES_JSON with fictional demo records before seeding"
        )
    hasher = PasswordHasher()
    _, session_factory = create_session_factory(get_settings().database_url)
    with session_factory.begin() as db:
        for record in users:
            email = normalize_email(record["email"])
            if not email.endswith(".test"):
                raise SystemExit(
                    "Seed user email addresses must use the reserved .test domain"
                )
            if len(record["password"]) < 12:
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
            if not db.scalar(select(User.id).where(User.email == email)):
                db.add(
                    User(
                        email=email,
                        full_name=record["full_name"],
                        password_hash=hasher.hash(record["password"]),
                        role=record["role"],
                        insurer_id=record.get("insurer_id"),
                    )
                )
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
                policy = dict(record)
                policy["effective_from"] = date.fromisoformat(policy["effective_from"])
                policy["effective_to"] = date.fromisoformat(policy["effective_to"])
                policy.setdefault("active", True)
                db.add(Policy(**policy))


if __name__ == "__main__":
    try:
        seed_demo()
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        sys.exit(f"Invalid synthetic seed data: {type(exc).__name__}")
