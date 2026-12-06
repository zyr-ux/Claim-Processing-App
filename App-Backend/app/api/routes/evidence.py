import logging

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor, get_actor, require_csrf
from app.core.config import get_settings
from app.db.models import AuditEvent, ClaimAssessment, Evidence
from app.db.session import get_db
from app.repositories.claims import get_scoped_claim
from app.schemas.claim import COLLISION_PHOTOS, EvidenceCategory, EvidenceDeleteInput, EvidenceRead
from app.services.file_storage import delete_upload, save_upload
from app.services.idempotency import reserve_idempotency
from app.services.revisions import record_claim_revision

router = APIRouter(prefix="/claims/{claim_id}/evidence", tags=["evidence"])
logger = logging.getLogger(__name__)


@router.post("", response_model=EvidenceRead, status_code=201)
def upload_evidence(
    claim_id: str,
    upload: UploadFile = File(...),
    category: EvidenceCategory = Form(EvidenceCategory.OTHER),
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(
        min_length=8, max_length=128, alias="Idempotency-Key"
    ),
):
    if actor.role != "claimant":
        raise HTTPException(
            status_code=403, detail="Only claimants can upload evidence"
        )
    get_scoped_claim(db, actor, claim_id)
    db.rollback()
    object_key, original_name, size_bytes, checksum, content_type = save_upload(upload)
    committed = False
    try:
        if category in COLLISION_PHOTOS and content_type not in {
            "image/png",
            "image/jpeg",
        }:
            raise HTTPException(
                status_code=422, detail="Photo categories require a JPEG or PNG"
            )
        claim = get_scoped_claim(db, actor, claim_id, for_update=True)
        replay = reserve_idempotency(
            db,
            actor,
            "evidence.upload",
            claim.id,
            idempotency_key,
            {"sha256": checksum, "category": category, "original_name": original_name},
        )
        if replay.response_body is not None:
            return replay.response_body
        if claim.status not in {
            "draft",
            "pending_information",
            "returned_for_information",
            "submitted",
        }:
            raise HTTPException(
                status_code=409, detail="Evidence cannot be added in the current state"
            )
        evidence = Evidence(
            claim_id=claim.id,
            uploaded_by=actor.id,
            object_key=object_key,
            original_name=original_name,
            category=category,
            content_type=content_type,
            size_bytes=size_bytes,
            sha256=checksum,
        )
        claim.revision += 1
        record_claim_revision(db, claim, actor)
        db.add(evidence)
        db.flush()
        db.add(
            AuditEvent(
                actor_id=actor.id,
                claim_id=claim.id,
                operation="evidence.uploaded",
                details={"evidence_id": evidence.id},
            )
        )
        result = EvidenceRead.model_validate(evidence)
        replay.response_body = result.model_dump(mode="json")
        db.commit()
        committed = True
        return result
    finally:
        if not committed:
            delete_upload(object_key)


@router.get("", response_model=list[EvidenceRead])
def list_evidence(
    claim_id: str, actor: Actor = Depends(get_actor), db: Session = Depends(get_db)
):
    claim = get_scoped_claim(db, actor, claim_id)
    evidence_items = db.scalars(
        select(Evidence)
        .where(Evidence.claim_id == claim.id)
        .order_by(Evidence.created_at)
    )
    return [EvidenceRead.model_validate(item) for item in evidence_items]


@router.delete("/{evidence_id}", status_code=204)
def delete_evidence(
    claim_id: str,
    evidence_id: str,
    payload: EvidenceDeleteInput,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(
        min_length=8, max_length=128, alias="Idempotency-Key"
    ),
):
    if actor.role != "claimant":
        raise HTTPException(status_code=403, detail="Only claimants can remove evidence")
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    replay = reserve_idempotency(
        db,
        actor,
        "evidence.delete",
        claim.id,
        idempotency_key,
        {"evidence_id": evidence_id, **payload.model_dump()},
    )
    if replay.response_body is not None:
        return Response(status_code=204)
    if claim.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="Claim revision is stale")
    if claim.status not in {"draft", "pending_information", "returned_for_information"}:
        raise HTTPException(
            status_code=409, detail="Evidence cannot be removed in the current claim state"
        )
    evidence = db.scalar(
        select(Evidence).where(Evidence.id == evidence_id, Evidence.claim_id == claim.id)
    )
    if evidence is None:
        raise HTTPException(status_code=404, detail="Evidence not found")
    assessment_references = db.scalars(
        select(ClaimAssessment.evidence_ids).where(ClaimAssessment.claim_id == claim.id)
    )
    if any(evidence.id in evidence_ids for evidence_ids in assessment_references):
        raise HTTPException(
            status_code=409, detail="Evidence used by a saved assessment cannot be removed"
        )

    object_key = evidence.object_key
    details = {
        "evidence_id": evidence.id,
        "original_name": evidence.original_name,
        "category": evidence.category,
        "sha256": evidence.sha256,
    }
    db.delete(evidence)
    claim.revision += 1
    record_claim_revision(db, claim, actor)
    db.add(
        AuditEvent(
            actor_id=actor.id,
            claim_id=claim.id,
            operation="evidence.deleted",
            details=details,
        )
    )
    replay.response_body = {}
    db.commit()
    try:
        delete_upload(object_key)
    except OSError:
        logger.exception("Evidence bytes could not be removed after metadata deletion")
    return Response(status_code=204)


@router.get("/{evidence_id}/download")
def download_evidence(
    claim_id: str,
    evidence_id: str,
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
):
    claim = get_scoped_claim(db, actor, claim_id)
    evidence = db.scalar(
        select(Evidence).where(
            Evidence.id == evidence_id, Evidence.claim_id == claim.id
        )
    )
    if evidence is None:
        raise HTTPException(status_code=404, detail="Evidence not found")
    root = get_settings().upload_dir.resolve()
    path = (root / evidence.object_key).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(status_code=404, detail="Evidence file not found")
    return FileResponse(
        path, media_type=evidence.content_type, filename=evidence.original_name
    )
