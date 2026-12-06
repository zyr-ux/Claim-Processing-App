from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import Actor, get_actor, require_csrf
from app.db.session import get_db
from app.memory.long_term import create_memory, delete_memory, list_memory, update_memory
from app.schemas.memory import MemoryCorrection, MemoryRead, MemoryWrite

router = APIRouter(prefix="/memory", tags=["governed memory"])


@router.get("/users/me", response_model=list[MemoryRead])
def list_user_memory(
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=100),
):
    return list_memory(db, actor, limit=limit)


@router.post("/users/me", response_model=MemoryRead, status_code=status.HTTP_201_CREATED)
def create_user_memory(
    payload: MemoryWrite,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    return create_memory(db, actor, payload)


@router.get("/claims/{claim_id}", response_model=list[MemoryRead])
def list_claim_memory(
    claim_id: str,
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=100),
):
    return list_memory(db, actor, claim_id=claim_id, limit=limit)


@router.post("/claims/{claim_id}", response_model=MemoryRead, status_code=status.HTTP_201_CREATED)
def create_claim_memory(
    claim_id: str,
    payload: MemoryWrite,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    return create_memory(db, actor, payload, claim_id=claim_id)


@router.patch("/{memory_id}", response_model=MemoryRead)
def correct_memory(
    memory_id: str,
    payload: MemoryCorrection,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    return update_memory(db, actor, memory_id, payload)


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_memory(
    memory_id: str,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    delete_memory(db, actor, memory_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
