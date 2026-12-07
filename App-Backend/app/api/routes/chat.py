from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.api.dependencies import Actor, get_actor, require_csrf
from app.db.session import get_db
from app.schemas.ai_jobs import AIJobRead, ChatJobInput
from app.services.ai_jobs import enqueue_ai_job, get_ai_job

router = APIRouter(prefix="/claims", tags=["chat"])


@router.post("/{claim_id}/chat", response_model=AIJobRead, status_code=202)
def enqueue_claim_chat(
    claim_id: str,
    payload: ChatJobInput,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    return enqueue_ai_job(
        db,
        actor,
        claim_id,
        "chat",
        idempotency_key,
        {"question": payload.question},
    )


@router.get("/jobs/{job_id}", response_model=AIJobRead)
def read_ai_job(
    job_id: str,
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
):
    return get_ai_job(db, actor, job_id)
