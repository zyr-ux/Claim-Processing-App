from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.db.models import AuditEvent, Claim, Evidence, GovernedMemory
from app.repositories.claims import get_scoped_claim
from app.schemas.memory import MemoryCorrection, MemoryWrite

MEMORY_KEYS = {"preferred_contact_channel", "vehicle_registration", "submitted_evidence_refs"}
CONTACT_CHANNELS = {"email", "phone", "mail"}
MAX_RETENTION_DAYS = 365


def _validate_value(
    db: Session, claim: Claim | None, key: str, value: dict[str, object]
) -> dict[str, object]:
    if key == "preferred_contact_channel" and claim is None:
        channel = value.get("channel")
        if set(value) == {"channel"} and channel in CONTACT_CHANNELS:
            return value
    if claim is not None and key == "vehicle_registration":
        registration = value.get("registration")
        if set(value) == {"registration"} and registration == claim.vehicle_registration:
            return value
    if claim is not None and key == "submitted_evidence_refs":
        evidence_ids = value.get("evidence_ids")
        if (
            set(value) == {"evidence_ids"}
            and isinstance(evidence_ids, list)
            and 1 <= len(evidence_ids) <= 20
            and all(isinstance(item, str) for item in evidence_ids)
            and set(evidence_ids)
            == set(db.scalars(select(Evidence.id).where(
                Evidence.claim_id == claim.id,
                Evidence.id.in_(evidence_ids),
                Evidence.uploaded_by == claim.claimant_id,
            )))
        ):
            return {"evidence_ids": sorted(set(evidence_ids))}
    raise HTTPException(status_code=422, detail="Memory value is not an approved verified fact")


def _validate_expiry(expires_at: datetime) -> None:
    now = datetime.now(UTC)
    if expires_at.tzinfo is None or expires_at <= now or expires_at > now + timedelta(days=MAX_RETENTION_DAYS):
        raise HTTPException(status_code=422, detail="Memory expiry must be within the next 365 days")


def list_memory(
    db: Session, actor: Actor, *, claim_id: str | None = None, limit: int = 50
) -> list[GovernedMemory]:
    if claim_id is None:
        return list(db.scalars(select(GovernedMemory).where(
            GovernedMemory.scope_type == "user",
            GovernedMemory.scope_id == actor.id,
            GovernedMemory.owner_id == actor.id,
            GovernedMemory.expires_at > datetime.now(UTC),
        ).order_by(GovernedMemory.created_at.desc(), GovernedMemory.id.desc()).limit(limit)))
    get_scoped_claim(db, actor, claim_id)
    return list(db.scalars(select(GovernedMemory).where(
        GovernedMemory.scope_type == "claim",
        GovernedMemory.scope_id == claim_id,
        GovernedMemory.owner_id == actor.id,
        GovernedMemory.expires_at > datetime.now(UTC),
    ).order_by(GovernedMemory.created_at.desc(), GovernedMemory.id.desc()).limit(limit)))


def create_memory(
    db: Session,
    actor: Actor,
    payload: MemoryWrite,
    *,
    claim_id: str | None = None,
) -> GovernedMemory:
    if actor.role != "claimant" or not payload.consent_granted:
        raise HTTPException(status_code=403, detail="Claimant consent is required for memory")
    _validate_expiry(payload.expires_at)
    claim = get_scoped_claim(db, actor, claim_id) if claim_id else None
    if payload.key not in MEMORY_KEYS:
        raise HTTPException(status_code=422, detail="Memory key is not allowed")
    value = _validate_value(db, claim, payload.key, payload.value)
    if (claim is None) != (payload.key == "preferred_contact_channel"):
        raise HTTPException(status_code=422, detail="Memory key does not match its scope")
    source_id = actor.id if claim is None else claim.id
    if payload.source_type != "claimant_confirmed":
        raise HTTPException(status_code=422, detail="Memory provenance is invalid")
    memory = GovernedMemory(
        scope_type="user" if claim is None else "claim",
        scope_id=actor.id if claim is None else claim.id,
        claim_id=claim.id if claim else None,
        owner_id=actor.id,
        key=payload.key,
        value=value,
        source_type=payload.source_type,
        source_id=source_id,
        confidence=1.0,
        consent_granted=True,
        sensitivity="personal" if claim is None else "claim",
        expires_at=payload.expires_at,
        created_by=actor.id,
    )
    db.add(memory)
    db.flush()
    db.add(AuditEvent(actor_id=actor.id, claim_id=claim.id if claim else None,
                      operation="memory.created", details={"memory_id": memory.id, "scope": memory.scope_type}))
    db.commit()
    db.refresh(memory)
    return memory


def update_memory(
    db: Session, actor: Actor, memory_id: str, payload: MemoryCorrection
) -> GovernedMemory:
    memory = db.scalar(select(GovernedMemory).where(
        GovernedMemory.id == memory_id,
        GovernedMemory.owner_id == actor.id,
        GovernedMemory.expires_at > datetime.now(UTC),
    ).with_for_update())
    if memory is None:
        raise HTTPException(status_code=404, detail="Memory not found")
    claim = get_scoped_claim(db, actor, memory.scope_id) if memory.scope_type == "claim" else None
    if not payload.consent_granted:
        raise HTTPException(status_code=422, detail="Use deletion to withdraw memory consent")
    _validate_expiry(payload.expires_at)
    memory.value = _validate_value(db, claim, memory.key, payload.value)
    expected_source_id = actor.id if claim is None else claim.id
    if payload.source_type != "claimant_confirmed":
        raise HTTPException(status_code=422, detail="Memory provenance is invalid")
    memory.source_type = payload.source_type
    memory.source_id = expected_source_id
    memory.expires_at = payload.expires_at
    memory.updated_at = datetime.now(UTC)
    db.add(AuditEvent(actor_id=actor.id, claim_id=claim.id if claim else None,
                      operation="memory.corrected", details={"memory_id": memory.id}))
    db.commit()
    db.refresh(memory)
    return memory


def delete_memory(db: Session, actor: Actor, memory_id: str) -> None:
    memory = db.scalar(select(GovernedMemory).where(
        GovernedMemory.id == memory_id,
        GovernedMemory.owner_id == actor.id,
    ).with_for_update())
    if memory is None:
        raise HTTPException(status_code=404, detail="Memory not found")
    claim_id = memory.scope_id if memory.scope_type == "claim" else None
    if claim_id:
        get_scoped_claim(db, actor, claim_id)
    db.add(AuditEvent(actor_id=actor.id, claim_id=claim_id,
                      operation="memory.deleted", details={"memory_id": memory.id}))
    db.delete(memory)
    db.commit()


def purge_expired_memory(db: Session, *, now: datetime | None = None) -> int:
    expired = list(db.scalars(select(GovernedMemory).where(
        GovernedMemory.expires_at <= (now or datetime.now(UTC))
    ).with_for_update(skip_locked=True).limit(500)))
    for memory in expired:
        db.add(AuditEvent(actor_id=memory.owner_id,
                          claim_id=memory.scope_id if memory.scope_type == "claim" else None,
                          operation="memory.expired", details={"memory_id": memory.id}))
        db.delete(memory)
    db.commit()
    return len(expired)
