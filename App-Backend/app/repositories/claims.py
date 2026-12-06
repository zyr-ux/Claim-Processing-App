from fastapi import HTTPException
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.db.models import Claim, ClaimAssessment, Policy, PolicyChunk, PolicySource, User
from app.retrieval.embeddings import EMBEDDING_IDENTITY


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


def get_scoped_policy(
    db: Session, actor: Actor, policy_id: str, *, version: str | None = None
) -> Policy:
    if actor.role not in {"claimant", "adjuster", "supervisor", "reference_admin"}:
        raise HTTPException(status_code=403, detail="Insufficient role")
    query = select(Policy).where(Policy.id == policy_id)
    if actor.role != "reference_admin":
        if actor.insurer_id is None:
            raise HTTPException(status_code=403, detail="Insufficient insurer scope")
        query = query.where(Policy.insurer_id == actor.insurer_id)
    if version is not None:
        query = query.where(Policy.version == version)
    policy = db.scalar(query)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    return policy


def search_policy_chunks(
    db: Session,
    actor: Actor,
    *,
    claim_id: str,
    policy_id: str,
    version: str,
    embedding: list[float],
    limit: int = 20,
) -> list[PolicyChunk]:
    claim = get_scoped_claim(db, actor, claim_id)
    if claim.policy_id != policy_id:
        raise HTTPException(status_code=404, detail="Policy not found")
    get_scoped_policy(db, actor, policy_id, version=version)
    if len(embedding) != 384:
        raise ValueError("Policy embeddings must have 384 dimensions")
    if not 1 <= limit <= 100:
        raise ValueError("Policy chunk result limit must be between 1 and 100")
    distance = PolicyChunk.embedding.cosine_distance(embedding)
    return list(
        db.scalars(
            select(PolicyChunk)
            .where(
                PolicyChunk.policy_id == policy_id,
                PolicyChunk.version == version,
                PolicyChunk.effective_from <= claim.incident_date,
                PolicyChunk.effective_to >= claim.incident_date,
                PolicyChunk.embedding.is_not(None),
                PolicyChunk.embedding_model == EMBEDDING_IDENTITY,
                PolicyChunk.source_id == select(PolicySource.id).where(
                    PolicySource.policy_id == policy_id,
                    PolicySource.version == version,
                ).order_by(PolicySource.created_at.desc(), PolicySource.id.desc()).limit(1).scalar_subquery(),
            )
            .order_by(distance)
            .limit(limit)
        )
    )


def list_scoped_assessments(
    db: Session, actor: Actor, claim_id: str
) -> list[ClaimAssessment]:
    get_scoped_claim(db, actor, claim_id)
    return list(
        db.scalars(
            select(ClaimAssessment)
            .where(ClaimAssessment.claim_id == claim_id)
            .order_by(ClaimAssessment.version.desc())
        )
    )
