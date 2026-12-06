from fastapi import HTTPException
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.db.models import Claim, User


def scoped_claims(actor: Actor) -> Select[Claim]:
    query = select(Claim)
    if actor.role == "claimant":
        return query.where(Claim.claimant_id == actor.id)
    if actor.role == "adjuster":
        return query.where(Claim.assigned_adjuster_id == actor.id)
    if actor.role == "supervisor" and actor.insurer_id is not None:
        return query.join(User, Claim.claimant_id == User.id).where(
            User.insurer_id == actor.insurer_id
        )
    raise HTTPException(status_code=403, detail="Insufficient role or insurer scope")


def get_scoped_claim(
    db: Session, actor: Actor, claim_id: str, *, for_update: bool = False
) -> Claim:
    query = scoped_claims(actor).where(Claim.id == claim_id)
    if for_update:
        query = query.with_for_update(of=Claim).execution_options(
            populate_existing=True
        )
    claim = db.scalar(query)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    return claim
