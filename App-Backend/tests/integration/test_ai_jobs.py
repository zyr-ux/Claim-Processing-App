import time
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import ReferenceImportJob
from app.db.session import create_session_factory
from app.services import ai_jobs

from .support import call


@pytest.mark.usefixtures("active_rate_card")
def test_assessment_retry_and_atomic_publication(actors, assigned_claim, monkeypatch):
    created, _, current_revision = assigned_claim
    claim_id, actor_id = created["id"], actors[1]
    revision = current_revision()["expected_revision"]
    from sqlalchemy import func

    from app.db.models import Claim, ClaimAssessment

    engine, sessions = create_session_factory(get_settings().database_url)
    try:
        with sessions.begin() as db:
            job = ReferenceImportJob(
                actor_id=actor_id,
                claim_id=claim_id,
                claim_revision=revision,
                kind="assessment",
                idempotency_key=uuid4().hex,
                status="running",
                started_at=datetime.now(UTC),
                input_data={"expected_revision": revision},
            )
            db.add(job)
            db.flush()
            job_id = job.id

        def timeout(*args):
            raise TimeoutError()

        with monkeypatch.context() as patch:
            patch.setattr(ai_jobs, "prepare_claim_assessment", timeout)
            ai_jobs._run_locked(sessions, job_id)
        with sessions.begin() as db:
            job = db.get(ReferenceImportJob, job_id)
            assert (job.status, job.error_code, job.result) == (
                "queued",
                "provider_unavailable",
                None,
            )
            job.status = "running"

        publish = ai_jobs._publish_assessment
        assessment_staged = False

        def fail_after_publish(*args):
            nonlocal assessment_staged
            assessment_staged = "assessment_id" in publish(*args)
            raise RuntimeError("Fixture failure before job completion")

        with monkeypatch.context() as patch:
            patch.setattr(
                ai_jobs,
                "prepare_claim_assessment",
                lambda *args: {"proposal": {}, "citations": []},
            )
            patch.setattr(ai_jobs, "_publish_assessment", fail_after_publish)
            ai_jobs._run_locked(sessions, job_id)
        assert assessment_staged
        with sessions() as db:
            job = db.get(ReferenceImportJob, job_id)
            claim = db.get(Claim, claim_id)
            assert (job.status, job.result) == ("failed", None)
            assert (claim.status, claim.revision) == ("under_assessment", revision)
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(ClaimAssessment)
                    .where(ClaimAssessment.claim_id == claim_id)
                )
                == 0
            )
    finally:
        engine.dispose()


def test_unconfigured_chat_fails_without_changing_claim(actors, assigned_claim):
    if get_settings().google_api_key is not None:
        pytest.skip("Requires an unconfigured provider")
    owner = actors[0]["owner"]
    _, claim, _ = assigned_claim
    claim_status = call(owner, "GET", claim)["status"]
    queued = call(
        owner,
        "POST",
        f"{claim}/chat",
        202,
        json={"question": "What does the policy say about late reporting?"},
    )
    for _ in range(90):
        completed = call(owner, "GET", f"claims/jobs/{queued['id']}")
        if completed["status"] not in {"queued", "running"}:
            break
        time.sleep(1)
    assert completed["status"] == "failed"
    assert completed["error_code"] == "provider_unconfigured"
    assert completed["result"] is None
    assert call(owner, "GET", claim)["status"] == claim_status
