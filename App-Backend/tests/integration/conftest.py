import io
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import User
from app.db.session import create_session_factory
from app.scripts.seed_demo import seed_demo
from .support import API, PASSWORD, call, job


@pytest.fixture
def actors(monkeypatch):
    if not API:
        pytest.skip("Requires an isolated Compose test stack")
    run_id = uuid4().hex[:12]
    roles = {
        "owner": "claimant",
        "other": "claimant",
        "handler": "adjuster",
        "supervisor": "supervisor",
        "admin": "reference_admin",
    }
    emails = {name: f"{name}-{run_id}@example.test" for name in roles}
    policy = {
        "id": str(uuid4()),
        "insurer_id": run_id,
        "policy_number": f"SYN-{run_id}",
        "vehicle_registration": "SYN1234",
        "named_insured": "Synthetic Owner",
        "effective_from": "2026-01-01",
        "effective_to": "2026-12-31",
    }
    alternate = {**policy, "id": str(uuid4()), "version": "2.0", "active": False}
    unrelated = {**policy, "id": str(uuid4()), "policy_number": f"SYN-OTHER-{run_id}"}
    monkeypatch.setenv("SEED_POLICIES_JSON", json.dumps([policy, alternate, unrelated]))
    monkeypatch.setenv(
        "SEED_USERS_JSON",
        json.dumps(
            [
                {
                    "email": emails[name],
                    "password": PASSWORD,
                    "role": role,
                    "insurer_id": run_id,
                    "full_name": f"Synthetic {name.title()}",
                }
                for name, role in roles.items()
            ]
        ),
    )
    seed_demo()
    engine, db_sessions = create_session_factory(get_settings().database_url)
    try:
        with db_sessions() as db:
            user_ids = dict(
                db.execute(
                    select(User.email, User.id).where(User.email.in_(emails.values()))
                ).all()
            )
    finally:
        engine.dispose()
    clients = {name: httpx.Client(base_url=API, timeout=30) for name in roles}
    try:
        for name, client in clients.items():
            session = call(
                client,
                "POST",
                "sessions",
                json={"email": emails[name], "password": PASSWORD},
            )
            client.headers["X-CSRF-Token"] = session["csrf_token"]
        yield clients, user_ids[emails["handler"]], policy, (alternate, unrelated)
    finally:
        for client in clients.values():
            client.close()


@pytest.fixture
def draft(actors):
    policy = actors[2]
    return {
        "policy_number": policy["policy_number"],
        "vehicle_registration": "SYN1234",
        "incident_date": "2026-01-01",
        "incident_time": "09:30:00",
        "incident_location": "Synthetic City",
        "driver_name": "Synthetic Owner",
        "driver_license_number": "SYN-LICENCE",
        "incident_description": "Synthetic collision causing front bumper damage.",
    }


@pytest.fixture
def claim_case(actors, draft):
    clients, _, _, _ = actors
    owner = clients["owner"]
    created = call(owner, "POST", "claims", 201, key="create-claim", json=draft)
    claim = f"claims/{created['id']}"

    def revision():
        return {"expected_revision": call(owner, "GET", claim)["revision"]}

    return created, claim, revision


@pytest.fixture
def uploaded_evidence(actors, claim_case):
    owner = actors[0]["owner"]
    _, claim, _ = claim_case
    evidence = {}
    categories = (
        "front_or_overall",
        "damage_closeup",
        "side_or_opposite",
        "policy_schedule",
    )
    for shade, category in enumerate(categories):
        photo = io.BytesIO()
        Image.new("RGB", (20, 20), (shade * 60, 0, 0)).save(photo, "PNG")
        evidence[category] = call(
            owner,
            "POST",
            f"{claim}/evidence",
            201,
            files={"upload": (f"{category}.png", photo.getvalue())},
            data={"category": category},
        )["id"]
        if category == "damage_closeup":
            png = photo.getvalue()
    return evidence, png


@pytest.fixture
def assigned_claim(actors, claim_case, uploaded_evidence):
    clients, adjuster_id, _, _ = actors
    owner, supervisor = clients["owner"], clients["supervisor"]
    _, claim, revision = claim_case
    assert (
        call(owner, "POST", f"{claim}/validate", json=revision())["status"]
        == "under_assessment"
    )
    call(
        supervisor,
        "POST",
        f"{claim}/assign",
        json={
            **revision(),
            "adjuster_id": adjuster_id,
            "reason": "Synthetic assignment",
        },
    )
    return claim_case


@pytest.fixture
def active_rate_card(actors):
    admin = actors[0]["admin"]
    rate_file = Path("data/repair_data/SYNTHETIC_REPAIR_RATE_CARD.csv")
    rate = job(
        admin,
        "admin/rate-cards/imports",
        files={"file": (rate_file.name, rate_file.read_bytes())},
        data={"name": f"Acceptance rate card {uuid4()}"},
    )
    job(admin, f"admin/rate-cards/{rate['result']['rate_card_version_id']}/activate")
