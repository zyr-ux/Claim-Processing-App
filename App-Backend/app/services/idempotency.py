import hashlib
import json

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.db.models import IdempotencyRecord


def reserve_idempotency(
    db: Session,
    actor: Actor,
    operation: str,
    scope_id: str,
    key: str,
    payload: dict,
) -> IdempotencyRecord:
    payload_hash = hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode()
    ).hexdigest()
    reservation = db.scalar(
        insert(IdempotencyRecord)
        .values(
            actor_id=actor.id,
            operation=operation,
            scope_id=scope_id,
            idempotency_key=key,
            payload_hash=payload_hash,
        )
        .on_conflict_do_nothing(constraint="uq_idempotency_actor_operation_scope_key")
        .returning(IdempotencyRecord)
    )
    if reservation is not None:
        return reservation
    previous = db.scalars(
        select(IdempotencyRecord).filter_by(
            actor_id=actor.id,
            operation=operation,
            scope_id=scope_id,
            idempotency_key=key,
        )
    ).one()
    if previous.payload_hash != payload_hash:
        raise HTTPException(
            status_code=409, detail="Idempotency key was reused with different input"
        )
    return previous
