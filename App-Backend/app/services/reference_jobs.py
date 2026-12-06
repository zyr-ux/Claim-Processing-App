import base64
from datetime import UTC, datetime, timedelta
from threading import Event, Thread
import hashlib

from sqlalchemy import select, update, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import OperationalError

from app.db.models import AuditEvent, Policy, PolicyChunk, PolicySource, RateCardVersion, ReferenceImportJob
from app.retrieval.embeddings import EMBEDDING_IDENTITY, embed_texts
from app.services.ingestion import (
    chunks_from_rendered_policy,
    extract_canonical_policy_text,
    persist_policy_ingestion,
    render_policy_pdf,
)
from app.services.rate_cards import import_rate_card

REFERENCE_JOB_KINDS = {"rate_card", "policy", "activate_policy", "activate_rate_card"}


def run_reference_job(session_factory: sessionmaker, job_id: str) -> None:
    lock_id = int.from_bytes(hashlib.sha256(job_id.encode()).digest()[:8], signed=True)
    with session_factory.kw["bind"].connect() as connection:
        acquired = connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": lock_id})
        connection.commit()
        if not acquired:
            return
        stop = Event()
        def heartbeat():
            while not stop.wait(15):
                with session_factory.begin() as db:
                    db.execute(update(ReferenceImportJob).where(
                        ReferenceImportJob.id == job_id,
                        ReferenceImportJob.status == "running",
                    ).values(started_at=datetime.now(UTC)))
        thread = Thread(target=heartbeat, daemon=True)
        thread.start()
        try:
            _run_reference_job(session_factory, job_id)
        finally:
            stop.set()
            thread.join()
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": lock_id})
            connection.commit()


def _run_reference_job(session_factory: sessionmaker, job_id: str) -> None:
    with session_factory() as db:
        job = db.scalar(
            select(ReferenceImportJob)
            .where(ReferenceImportJob.id == job_id)
            .with_for_update()
        )
        if job is None or job.kind not in REFERENCE_JOB_KINDS or job.status not in {"queued", "running"}:
            return
        if job.attempts >= 3:
            job.status = "failed"
            job.error_code = "retry_limit_exceeded"
            job.completed_at = datetime.now(UTC)
            db.commit()
            return
        job.status = "running"
        job.started_at = datetime.now(UTC)
        job.attempts += 1
        kind = job.kind
        data = dict(job.input_data)
        db.commit()


    try:
        if kind == "rate_card":
            result = _run_rate_card(session_factory, data, job_id)
        elif kind == "policy":
            result = _run_policy(session_factory, data)
        elif kind == "activate_policy":
            result = _activate_policy(session_factory, data, job_id)
        elif kind == "activate_rate_card":
            result = _activate_rate_card(session_factory, data, job_id)
        else:
            raise ValueError("Unsupported reference import type")
        status = "succeeded"
        error_code = None
    except (OperationalError, TimeoutError, ConnectionError):
        result = None
        status = "queued"
        error_code = "transient_import_failure"
    except Exception:
        result = None
        status = "failed"
        error_code = "reference_import_failed"

    with session_factory() as db:
        job = db.scalar(
            select(ReferenceImportJob)
            .where(ReferenceImportJob.id == job_id)
            .with_for_update()
        )
        if job is None or job.status != "running":
            return
        job.status = status
        job.result = result
        job.error_code = error_code
        job.completed_at = datetime.now(UTC)
        db.commit()


def recover_reference_jobs(session_factory: sessionmaker) -> None:
    with session_factory() as db:
        job_ids = list(db.scalars(select(ReferenceImportJob.id).where(
            ReferenceImportJob.kind.in_(REFERENCE_JOB_KINDS),
            (ReferenceImportJob.status == "queued") |
            ((ReferenceImportJob.status == "running") &
             (ReferenceImportJob.started_at < datetime.now(UTC) - timedelta(minutes=2)))
        ).limit(100)))
    for job_id in job_ids:
        run_reference_job(session_factory, job_id)


def _run_rate_card(session_factory: sessionmaker, data: dict, job_id: str) -> dict:
    contents = base64.b64decode(data["contents"], validate=True)
    with session_factory() as db:
        job = db.get(ReferenceImportJob, job_id)
        version = import_rate_card(
            db,
            name=data["name"],
            source_name=data["source_name"],
            contents=contents,
            actor_id=job.actor_id,
        )
        version_id = version.id
        db.commit()
    return {"rate_card_version_id": version_id}


def _run_policy(session_factory: sessionmaker, data: dict) -> dict:
    source_text, _ = extract_canonical_policy_text(data["contents"])
    rendered = render_policy_pdf(source_text)
    chunks = chunks_from_rendered_policy(rendered)
    vectors = embed_texts([chunk.content for chunk in chunks])
    with session_factory() as db:
        policy = db.get(Policy, data["policy_id"])
        if policy is None:
            raise ValueError("Policy schedule no longer exists")
        source = persist_policy_ingestion(
            db,
            policy,
            source_name=data["source_name"],
            source_text=source_text,
            chunks=chunks,
            embed=lambda _: vectors,
            embedding_model=EMBEDDING_IDENTITY,
            rendered=rendered,
        )
        source_id = source.id
        db.commit()
    return {
        "policy_source_id": source_id,
        "source_sha256": source.sha256,
        "rendered_sha256": source.rendered_sha256,
        "chunk_count": len(chunks),
        "page_count": len(rendered.page_texts),
    }


def _activate_policy(session_factory: sessionmaker, data: dict, job_id: str) -> dict:
    with session_factory.begin() as db:
        policy = db.scalar(select(Policy).where(Policy.id == data["policy_id"]).with_for_update())
        if policy is None:
            raise ValueError("Policy schedule no longer exists")
        source_ids = select(PolicySource.id).where(PolicySource.policy_id == policy.id)
        chunks_exist = db.scalar(select(PolicyChunk.id).where(PolicyChunk.source_id.in_(source_ids)).limit(1))
        if chunks_exist is None:
            raise ValueError("Policy must have imported chunks before activation")
        db.execute(
            update(Policy)
            .where(Policy.insurer_id == policy.insurer_id, Policy.policy_number == policy.policy_number)
            .values(active=False)
        )
        policy.active = True
        job = db.get(ReferenceImportJob, job_id)
        db.add(AuditEvent(actor_id=job.actor_id, operation="policy.activated", details={"policy_id": policy.id, "version": policy.version}))
        return {"policy_id": policy.id, "version": policy.version}


def _activate_rate_card(session_factory: sessionmaker, data: dict, job_id: str) -> dict:
    with session_factory.begin() as db:
        version = db.scalar(
            select(RateCardVersion).where(RateCardVersion.id == data["version_id"]).with_for_update()
        )
        if version is None:
            raise ValueError("Rate card version no longer exists")
        db.execute(update(RateCardVersion).where(RateCardVersion.active.is_(True)).values(active=False))
        version.active = True
        job = db.get(ReferenceImportJob, job_id)
        db.add(AuditEvent(actor_id=job.actor_id, operation="rate_card.activated", details={"version_id": version.id}))
        return {"rate_card_version_id": version.id, "name": version.name}
