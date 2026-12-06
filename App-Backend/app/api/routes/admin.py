import base64
import hashlib
import json
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.dependencies import Actor, get_actor, require_csrf, require_roles
from app.db.models import AuditEvent, Policy, PolicySource, RateCardVersion, ReferenceImportJob
from app.db.session import get_db
from app.services.reference_jobs import run_reference_job


router = APIRouter(prefix="/admin", tags=["reference administration"])
MAX_IMPORT_BYTES = 2 * 1024 * 1024


class ImportJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: str
    status: str
    attempts: int
    result: dict | None
    error_code: str | None
    created_at: datetime
    completed_at: datetime | None


async def _read_upload(file: UploadFile) -> bytes:
    contents = await file.read(MAX_IMPORT_BYTES + 1)
    if len(contents) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Reference import exceeds 2 MiB")
    if not contents:
        raise HTTPException(status_code=422, detail="Reference import file is empty")
    return contents


def _enqueue(
    db: Session,
    actor: Actor,
    kind: str,
    key: str,
    input_data: dict,
) -> tuple[ReferenceImportJob, bool]:
    canonical = json.dumps(input_data, sort_keys=True, separators=(",", ":"))
    request_hash = hashlib.sha256(canonical.encode()).hexdigest()
    input_record = {**input_data, "request_hash": request_hash}
    job = db.scalar(
        insert(ReferenceImportJob)
        .values(
            actor_id=actor.id,
            kind=kind,
            idempotency_key=key,
            input_data=input_record,
        )
        .on_conflict_do_nothing(constraint="uq_reference_job_idempotency")
        .returning(ReferenceImportJob)
    )
    if job is None:
        job = db.scalar(
            select(ReferenceImportJob).where(
                ReferenceImportJob.actor_id == actor.id,
                ReferenceImportJob.kind == kind,
                ReferenceImportJob.idempotency_key == key,
            )
        )
        if job is None:
            raise HTTPException(status_code=409, detail="Import request could not be reserved")
        if job.input_data.get("request_hash") != request_hash:
            raise HTTPException(status_code=409, detail="Idempotency key was reused with different input")
        return job, False
    db.add(
        AuditEvent(
            actor_id=actor.id,
            operation="reference.import_queued",
            details={"job_id": job.id, "kind": kind},
        )
    )
    db.commit()
    return job, True


@router.post("/policies/{policy_id}/imports", response_model=ImportJobRead, status_code=202)
async def queue_policy_import(
    policy_id: str,
    background: BackgroundTasks,
    request: Request,
    file: UploadFile = File(...),
    actor: Actor = Depends(require_roles("reference_admin")),
    csrf_actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    policy = db.get(Policy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    contents = await _read_upload(file)
    try:
        source_text = contents.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="Policy source must be UTF-8 text") from exc
    job, _ = _enqueue(
        db,
        actor,
        "policy",
        idempotency_key,
        {
            "policy_id": policy.id,
            "source_name": file.filename or "policy.md",
            "contents": source_text,
        },
    )
    if job.status == "queued":
        background.add_task(run_reference_job, request.app.state.session_factory, job.id)
    return job


@router.post("/rate-cards/imports", response_model=ImportJobRead, status_code=202)
async def queue_rate_card_import(
    background: BackgroundTasks,
    request: Request,
    name: str = Form(min_length=1, max_length=80),
    file: UploadFile = File(...),
    actor: Actor = Depends(require_roles("reference_admin")),
    csrf_actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    normalized_name = name.strip()
    if not normalized_name:
        raise HTTPException(status_code=422, detail="Rate card version name is required")
    contents = await _read_upload(file)
    job, _ = _enqueue(
        db,
        actor,
        "rate_card",
        idempotency_key,
        {
            "name": normalized_name,
            "source_name": file.filename or "rate-card.csv",
            "contents": base64.b64encode(contents).decode("ascii"),
        },
    )
    if job.status == "queued":
        background.add_task(run_reference_job, request.app.state.session_factory, job.id)
    return job


@router.get("/import-jobs/{job_id}", response_model=ImportJobRead)
def get_import_job(
    job_id: str,
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
):
    if actor.role != "reference_admin":
        raise HTTPException(status_code=403, detail="Insufficient role")
    job = db.get(ReferenceImportJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Import job not found")
    return job


@router.post("/import-jobs/{job_id}/retry", response_model=ImportJobRead, status_code=202)
def retry_import_job(
    job_id: str,
    background: BackgroundTasks,
    request: Request,
    actor: Actor = Depends(require_roles("reference_admin")),
    csrf_actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    job = db.scalar(
        select(ReferenceImportJob)
        .where(ReferenceImportJob.id == job_id)
        .with_for_update()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Import job not found")
    if job.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed imports can be retried")
    if job.attempts >= 3:
        raise HTTPException(status_code=409, detail="Import retry limit reached")
    job.status = "queued"
    job.error_code = None
    job.completed_at = None
    db.add(AuditEvent(actor_id=actor.id, operation="reference.import_retried", details={"job_id": job.id}))
    db.commit()
    background.add_task(run_reference_job, request.app.state.session_factory, job.id)
    return job


@router.post("/policies/{policy_id}/activate", response_model=ImportJobRead, status_code=202)
def activate_policy(
    policy_id: str,
    background: BackgroundTasks,
    request: Request,
    actor: Actor = Depends(require_roles("reference_admin")),
    csrf_actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    policy = db.get(Policy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    has_source = db.scalar(select(PolicySource.id).where(PolicySource.policy_id == policy.id))
    if has_source is None:
        raise HTTPException(status_code=409, detail="Policy source must be imported before activation")
    job, _ = _enqueue(
        db,
        actor,
        "activate_policy",
        idempotency_key,
        {"policy_id": policy_id},
    )
    if job.status == "queued":
        background.add_task(run_reference_job, request.app.state.session_factory, job.id)
    return job


@router.post("/rate-cards/{version_id}/activate", response_model=ImportJobRead, status_code=202)
def activate_rate_card_version(
    version_id: str,
    background: BackgroundTasks,
    request: Request,
    actor: Actor = Depends(require_roles("reference_admin")),
    csrf_actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    version = db.get(RateCardVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Rate card version not found")
    job, _ = _enqueue(
        db,
        actor,
        "activate_rate_card",
        idempotency_key,
        {"version_id": version_id},
    )
    if job.status == "queued":
        background.add_task(run_reference_job, request.app.state.session_factory, job.id)
    return job
