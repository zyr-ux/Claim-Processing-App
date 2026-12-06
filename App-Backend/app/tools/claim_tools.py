from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.db.models import (
    AuditEvent,
    ClaimAssessment,
    ClaimNote,
    Evidence,
    EvidenceRequest,
    User,
)
from app.repositories.claims import get_scoped_claim
from app.retrieval.retriever import retrieve_policy_context
from app.schemas.claim import ClaimRead
from app.schemas.review import ReviewDecisionInput
from app.services.claim_validation import validate_submission
from app.services.revisions import record_claim_revision
from app.services.reviews import decide_review


def get_claim(db: Session, actor: Actor, claim_id: str) -> dict:
    claim = get_scoped_claim(db, actor, claim_id)
    return ClaimRead.model_validate(claim).model_dump(mode="json")


def list_claim_evidence(db: Session, actor: Actor, claim_id: str) -> list[dict]:
    get_scoped_claim(db, actor, claim_id)
    rows = db.scalars(
        select(Evidence)
        .where(Evidence.claim_id == claim_id)
        .order_by(Evidence.created_at, Evidence.id)
    )
    return [
        {
            "id": row.id,
            "claim_id": row.claim_id,
            "category": row.category,
            "content_type": row.content_type,
            "size_bytes": row.size_bytes,
            "sha256": row.sha256,
            "created_at": row.created_at.isoformat(),
            "download_path": f"/api/v1/claims/{claim_id}/evidence/{row.id}/download",
        }
        for row in rows
    ]


def validate_claim_completeness(db: Session, actor: Actor, claim_id: str) -> dict:
    claim = get_scoped_claim(db, actor, claim_id)
    claimant = db.get(User, claim.claimant_id)
    if claimant is None:
        raise HTTPException(status_code=409, detail="Claimant account is unavailable")
    result = validate_submission(db, claim, claimant, claim.submitted_at or datetime.now(UTC))
    return {"missing": result.missing, "review_flags": result.review_flags}


def search_policy_clauses(
    db: Session, actor: Actor, claim_id: str, question: str
) -> list[dict]:
    return retrieve_policy_context(db, actor, claim_id=claim_id, question=question)


def check_policy_coverage(db: Session, actor: Actor, claim_id: str) -> dict:
    assessment = _latest_assessment(db, actor, claim_id)
    return {
        "assessment_id": assessment.id,
        "version": assessment.version,
        "rule_results": assessment.result.get("rule_results", []),
        "review_flags": assessment.result.get("review_flags", []),
    }


def calculate_deductible(db: Session, actor: Actor, claim_id: str) -> dict:
    return _latest_assessment(db, actor, claim_id).result["deductible"]


def calculate_repair_estimate(db: Session, actor: Actor, claim_id: str) -> dict | None:
    return _latest_assessment(db, actor, claim_id).result.get("estimate")


def request_additional_evidence(
    db: Session,
    actor: Actor,
    claim_id: str,
    *,
    expected_revision: int,
    checklist: str,
    due_at: datetime | None,
    reason: str,
) -> dict:
    if actor.role != "adjuster":
        raise HTTPException(status_code=403, detail="Only assigned adjusters can request evidence")
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    _check_revision_and_status(claim, expected_revision, {"under_assessment", "pending_information"})
    request = EvidenceRequest(
        claim_id=claim.id,
        requested_by=actor.id,
        checklist=checklist,
        reason=reason,
        due_at=due_at,
    )
    claim.status = "pending_information"
    claim.revision += 1
    db.add(request)
    db.flush()
    record_claim_revision(db, claim, actor)
    db.add(
        AuditEvent(
            actor_id=actor.id,
            claim_id=claim.id,
            operation="claim.information_requested",
            reason=reason,
            details={"request_id": request.id, "due_at": due_at.isoformat() if due_at else None},
        )
    )
    return {"id": request.id, "claim_id": claim.id, "status": request.status}


def update_claim_status(
    db: Session,
    actor: Actor,
    claim_id: str,
    *,
    target_status: str,
    expected_revision: int,
    checklist: str,
    due_at: datetime | None,
    reason: str,
) -> dict:
    if target_status != "pending_information":
        raise HTTPException(status_code=422, detail="Only an evidence request may move a claim to pending information")
    return request_additional_evidence(
        db,
        actor,
        claim_id,
        expected_revision=expected_revision,
        checklist=checklist,
        due_at=due_at,
        reason=reason,
    )


def assign_claim(
    db: Session,
    actor: Actor,
    claim_id: str,
    *,
    expected_revision: int,
    adjuster_id: str,
    reason: str,
) -> dict:
    if actor.role != "supervisor":
        raise HTTPException(status_code=403, detail="Only supervisors can assign claims")
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    _check_revision_and_status(claim, expected_revision, {claim.status})
    adjuster = db.get(User, adjuster_id)
    if not adjuster or adjuster.role != "adjuster" or adjuster.insurer_id != actor.insurer_id:
        raise HTTPException(status_code=422, detail="Adjuster is outside supervisor scope")
    claim.assigned_adjuster_id = adjuster.id
    claim.revision += 1
    record_claim_revision(db, claim, actor)
    db.add(
        AuditEvent(
            actor_id=actor.id,
            claim_id=claim.id,
            operation="claim.assigned",
            reason=reason,
            details={"adjuster_id": adjuster.id},
        )
    )
    return {"claim_id": claim.id, "assigned_adjuster_id": adjuster.id, "revision": claim.revision}


def create_review_decision(
    db: Session,
    actor: Actor,
    claim_id: str,
    *,
    idempotency_key: str,
    payload: ReviewDecisionInput,
) -> dict:
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    decision = decide_review(
        db, actor, claim, payload, idempotency_key, commit=False
    )
    return {
        "id": decision.id,
        "claim_id": decision.claim_id,
        "assessment_id": decision.assessment_id,
        "decision": decision.decision,
    }


def add_claim_note(
    db: Session,
    actor: Actor,
    claim_id: str,
    *,
    content: str,
    audience: str,
) -> dict:
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    if audience == "internal" and actor.role not in {"adjuster", "supervisor"}:
        raise HTTPException(status_code=403, detail="Internal notes are restricted to claim handlers")
    note = ClaimNote(
        claim_id=claim.id,
        actor_id=actor.id,
        audience=audience,
        content=content,
    )
    db.add(note)
    db.flush()
    db.add(
        AuditEvent(
            actor_id=actor.id,
            claim_id=claim.id,
            operation="claim.note_added",
            details={"note_id": note.id, "audience": audience},
        )
    )
    return {"id": note.id, "claim_id": claim.id, "audience": audience}


def _latest_assessment(db: Session, actor: Actor, claim_id: str) -> ClaimAssessment:
    claim = get_scoped_claim(db, actor, claim_id)
    assessment = db.scalar(
        select(ClaimAssessment)
        .where(ClaimAssessment.claim_id == claim_id)
        .order_by(ClaimAssessment.version.desc())
        .limit(1)
    )
    if assessment is None:
        raise HTTPException(status_code=409, detail="Claim has no assessment")
    if assessment.claim_revision != claim.revision:
        raise HTTPException(status_code=409, detail="Claim assessment is stale")
    return assessment


def _check_revision_and_status(claim, expected_revision: int, statuses: set[str]) -> None:
    if claim.revision != expected_revision:
        raise HTTPException(status_code=409, detail="Claim revision is stale")
    if claim.status not in statuses:
        raise HTTPException(status_code=409, detail="Claim state does not allow this operation")
