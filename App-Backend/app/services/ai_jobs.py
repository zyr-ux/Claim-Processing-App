from datetime import UTC, datetime, timedelta
import hashlib
import logging

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.api.dependencies import Actor
from app.agents.claim_assessment import analyze_claim_photo, prepare_claim_assessment
from app.agents.claim_assistant import handle_claim_question
from app.db.models import AIJob, ChatTurn, User
from app.repositories.claims import get_scoped_claim
from app.services.assessments import create_assessment
from app.schemas.assessment import AssessmentInput
from app.core.config import get_settings
from app.memory.short_term import build_short_term_context

AI_JOB_KINDS = {"chat", "assessment", "image_observation"}
logger = logging.getLogger(__name__)
SAFE_JOB_ERRORS = {
    "provider_unconfigured",
    "provider_request_failed",
    "provider_empty_response",
    "stale_job",
    "scope_changed",
    "citation_validation_failed",
    "image_evidence_unavailable",
    "provider_output_invalid",
}


def enqueue_ai_job(db: Session, actor: Actor, claim_id: str, kind: str, key: str, data: dict) -> AIJob:
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    if kind in {"assessment", "image_observation"} and (actor.role != "adjuster" or claim.assigned_adjuster_id != actor.id):
        raise HTTPException(status_code=403, detail="Only the assigned adjuster can run this job")
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": 4_932_105_728})
    existing = db.scalar(select(AIJob).where(AIJob.actor_id == actor.id, AIJob.kind == kind, AIJob.idempotency_key == key))
    if existing:
        previous_input = dict(existing.input_data)
        if kind == "chat":
            previous_input.pop("context", None)
        if existing.claim_id != claim_id or previous_input != data:
            raise HTTPException(status_code=409, detail="Idempotency key was used with different input")
        return existing
    if kind == "assessment":
        if claim.status != "under_assessment":
            raise HTTPException(status_code=409, detail="Claim is not ready for assessment")
        if data.get("expected_revision") != claim.revision:
            raise HTTPException(status_code=409, detail="Claim revision is stale")
    settings = get_settings()
    jobs_today = db.scalar(
        select(func.count(AIJob.id)).where(
            AIJob.kind.in_(AI_JOB_KINDS),
            AIJob.created_at >= datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0),
        )
    ) or 0
    if settings.ai_daily_budget == 0 or jobs_today >= settings.ai_daily_budget:
        raise HTTPException(status_code=429, detail="AI job budget is exhausted")
    if kind == "chat":
        history = list(db.scalars(select(ChatTurn).where(
            ChatTurn.claim_id == claim.id,
            ChatTurn.actor_id == actor.id,
            ChatTurn.expires_at > datetime.now(UTC),
        ).order_by(ChatTurn.created_at.desc()).limit(16)))
        history.reverse()
        data = {**data, "context": {
            "status": claim.status, "incident_type": claim.incident_type,
            "incident_date": claim.incident_date.isoformat(), "review_flags": claim.review_flags,
            "recent_conversation": build_short_term_context(
                [{"role": turn.role, "content": turn.content} for turn in history]
            ),
        }}
    job = AIJob(actor_id=actor.id, claim_id=claim.id, kind=kind, idempotency_key=key,
                claim_revision=claim.revision, input_data=data)
    db.add(job)
    db.flush()
    if kind == "chat":
        db.add(ChatTurn(
            claim_id=claim.id, actor_id=actor.id, job_id=job.id, role="user",
            content=data["question"], expires_at=datetime.now(UTC) + timedelta(days=30),
        ))
    db.commit()
    db.refresh(job)
    return job


def get_ai_job(db: Session, actor: Actor, job_id: str) -> AIJob:
    job = db.get(AIJob, job_id)
    if job is None or job.kind not in AI_JOB_KINDS or job.claim_id is None:
        raise HTTPException(status_code=404, detail="Job not found")
    get_scoped_claim(db, actor, job.claim_id)
    if actor.id != job.actor_id and actor.role not in {"supervisor", "reference_admin"}:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


def recover_ai_jobs(session_factory: sessionmaker) -> None:
    with session_factory() as db:
        ids = list(db.scalars(select(AIJob.id).where(
            AIJob.kind.in_(AI_JOB_KINDS),
            (AIJob.status == "queued") |
            ((AIJob.status == "running") & (AIJob.started_at < datetime.now(UTC) - timedelta(minutes=2)))
        ).order_by(AIJob.created_at).limit(20)))
    for job_id in ids:
        run_ai_job(session_factory, job_id)


def run_ai_job(session_factory: sessionmaker, job_id: str) -> None:
    lock = int.from_bytes(hashlib.sha256(job_id.encode()).digest()[:8], signed=True)
    with session_factory.kw["bind"].connect() as connection:
        if not connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": lock}):
            return
        connection.commit()
        try:
            _run_locked(session_factory, job_id)
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": lock})
            connection.commit()


def _run_locked(session_factory: sessionmaker, job_id: str) -> None:
    with session_factory.begin() as db:
        job = db.scalar(select(AIJob).where(AIJob.id == job_id).with_for_update())
        if job is None or job.kind not in AI_JOB_KINDS or job.status not in {"queued", "running"}:
            return
        settings = get_settings()
        if job.attempts >= settings.ai_max_attempts:
            job.status, job.error_code = "failed", "retry_limit_exceeded"
            job.completed_at = datetime.now(UTC)
            return
        job.attempts += 1
        job.status, job.started_at = "running", datetime.now(UTC)
        kind, data, claim_id, revision, actor_id = job.kind, dict(job.input_data), job.claim_id, job.claim_revision, job.actor_id

    stage = "prepare"
    try:
        with session_factory() as db:
            if claim_id is None:
                raise ValueError("scope_changed")
            actor = _job_actor(db, actor_id, claim_id, revision, kind)
            db.rollback()
            if kind == "assessment":
                payload = AssessmentInput.model_validate(data)
                result = prepare_claim_assessment(db, actor, claim_id, payload)
            elif kind == "image_observation":
                result = analyze_claim_photo(db, claim_id, data["evidence_id"])
            else:
                result = handle_claim_question(
                    data["question"], claim_id, actor, data["context"], db
                )
        stage = "publish"
        with session_factory.begin() as db:
            actor = _job_actor(db, actor_id, claim_id, revision, kind, for_update=True)
            job = db.scalar(select(AIJob).where(AIJob.id == job_id).with_for_update())
            if job is None or job.status != "running":
                return
            if kind == "assessment":
                result.update(
                    _publish_assessment(db, actor, claim_id, job_id, payload, result)
                )
            elif kind == "chat":
                db.add(ChatTurn(
                    claim_id=claim_id, actor_id=actor_id, job_id=job_id,
                    role="assistant",
                    content=result["proposal"]["plain_language_summary"],
                    expires_at=datetime.now(UTC) + timedelta(days=30),
                ))
            job.status = "succeeded"
            job.result = {"provider": "google-genai", "model": settings.ai_model, **result}
            job.error_code = None
            job.completed_at = datetime.now(UTC)
    except Exception as exc:
        transient = isinstance(exc, (TimeoutError, ConnectionError))
        logger.warning(
            "AI job %s (%s) failed during %s: %s [%s]",
            job_id, kind, stage, type(exc).__name__, _safe_job_error(exc),
        )
        with session_factory.begin() as db:
            job = db.scalar(select(AIJob).where(AIJob.id == job_id).with_for_update())
            if job is None or job.status != "running":
                return
            job.status = "queued" if transient and job.attempts < get_settings().ai_max_attempts else "failed"
            job.error_code = "provider_unavailable" if transient else _safe_job_error(exc)
            if job.status == "failed":
                job.completed_at = datetime.now(UTC)


def _safe_job_error(exc: Exception) -> str:
    message = str(exc)
    return message if message in SAFE_JOB_ERRORS else "provider_or_output_invalid"


def _job_actor(db: Session, actor_id: str, claim_id: str, revision: int | None,
               kind: str, *, for_update: bool = False) -> Actor:
    actor_row = db.get(User, actor_id)
    if actor_row is None or not actor_row.active:
        raise ValueError("scope_changed")
    actor = Actor(actor_id, actor_row.role, actor_row.insurer_id)
    if kind != "chat" and actor.role != "adjuster":
        raise ValueError("scope_changed")
    try:
        claim = get_scoped_claim(db, actor, claim_id, for_update=for_update)
    except HTTPException as exc:
        raise ValueError("scope_changed") from exc
    if claim.revision != revision:
        raise ValueError("stale_job")
    return actor


def _publish_assessment(db: Session, actor: Actor, claim_id: str, job_id: str,
                        assessment_input: AssessmentInput,
                        assessment_result: dict) -> dict:
    image_evidence_ids = {
        evidence_id
        for item in assessment_input.repair_items
        for evidence_id in item.evidence_ids
    }
    image_jobs = db.scalars(select(AIJob).where(
        AIJob.claim_id == claim_id,
        AIJob.kind == "image_observation",
        AIJob.status == "succeeded",
        AIJob.claim_revision == assessment_input.expected_revision,
    ))
    observations = [
        {"evidence_id": job.input_data["evidence_id"], **job.result["observations"]}
        for job in image_jobs
        if job.input_data.get("evidence_id") in image_evidence_ids and job.result
    ]
    assessment = create_assessment(
        db, actor, claim_id, assessment_input, f"ai-job-{job_id}", commit=False,
        assessment_support={
            "narrative": assessment_result["proposal"],
            "citations": assessment_result["citations"],
            "visual_observations": observations,
        },
    )
    if isinstance(assessment, dict):
        return {"assessment": assessment}
    return {
        "assessment_id": assessment.id,
        "deterministic_assessment": assessment.result,
        "visual_observations": observations,
    }


