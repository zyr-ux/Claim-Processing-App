import base64
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import ReferenceImportJob, User
from app.db.session import create_session_factory
from .support import call, job


def test_rate_import_replay_and_interrupted_job_recovery(actors):
    admin = actors[0]["admin"]
    rate_file = Path("data/repair_data/SYNTHETIC_REPAIR_RATE_CARD.csv")
    rate_args = {
        "files": {"file": (rate_file.name, rate_file.read_bytes())},
        "data": {"name": "Acceptance rate card"},
    }
    rate = job(admin, "admin/rate-cards/imports", key="rate-import", **rate_args)
    assert (
        job(admin, "admin/rate-cards/imports", key="rate-import", **rate_args)["id"]
        == rate["id"]
    )
    rate_id = rate["result"]["rate_card_version_id"]
    verify_import_recovery(admin, rate_file, rate_id)


def verify_import_recovery(admin, rate_file, rate_id):
    email = call(admin, "GET", "sessions/current")["email"]
    engine, sessions = create_session_factory(get_settings().database_url)
    try:
        with sessions.begin() as db:
            actor_id = db.scalar(select(User.id).where(User.email == email))
            interrupted = ReferenceImportJob(
                actor_id=actor_id,
                kind="rate_card",
                idempotency_key=uuid4().hex,
                status="running",
                attempts=1,
                started_at=datetime.now(UTC) - timedelta(minutes=3),
                input_data={
                    "name": "Acceptance rate card",
                    "source_name": rate_file.name,
                    "contents": base64.b64encode(rate_file.read_bytes()).decode(),
                },
            )
            db.add(interrupted)
            db.flush()
            path = f"admin/import-jobs/{interrupted.id}"
        for _ in range(25):
            current = call(admin, "GET", path)
            if current["status"] == "succeeded":
                assert current["attempts"] == 2
                assert current["result"]["rate_card_version_id"] == rate_id
                return
            time.sleep(1)
        pytest.fail(f"Interrupted import was not recovered: {current}")
    finally:
        engine.dispose()
