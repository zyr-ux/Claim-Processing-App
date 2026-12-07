from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor, require_csrf, require_roles
from app.db.models import ReviewDecision
from app.db.session import get_db
from app.repositories.claims import get_scoped_claim
from app.schemas.review import ReviewDecisionInput, ReviewDecisionRead
from app.services.reviews import decide_review

router = APIRouter(prefix="/claims", tags=["review"])


@router.post(
    "/{claim_id}/review-decisions",
    response_model=ReviewDecisionRead,
    status_code=201,
)
def create_claim_review_decision(
    claim_id: str,
    payload: ReviewDecisionInput,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    if actor.role != "supervisor":
        raise HTTPException(status_code=403, detail="Only supervisors can decide reviews")
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    return decide_review(db, actor, claim, payload, idempotency_key)


@router.get("/{claim_id}/review-decisions", response_model=list[ReviewDecisionRead])
def list_claim_review_decisions(
    claim_id: str,
    actor: Actor = Depends(require_roles("adjuster", "supervisor")),
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=100),
):
    get_scoped_claim(db, actor, claim_id)
    return list(
        db.scalars(
            select(ReviewDecision)
            .where(ReviewDecision.claim_id == claim_id)
            .order_by(ReviewDecision.created_at.desc(), ReviewDecision.id.desc())
            .limit(limit)
        )
    )
