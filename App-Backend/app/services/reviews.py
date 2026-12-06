from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.api.dependencies import Actor
from app.db.models import AuditEvent, Claim, ClaimAssessment, EvidenceRequest, ReviewDecision
from app.schemas.review import ReviewDecisionInput
from app.schemas.review import ReviewDecisionRead
from app.services.idempotency import reserve_idempotency
from app.services.revisions import record_claim_revision


def decide_review(
    db: Session,
    actor: Actor,
    claim: Claim,
    payload: ReviewDecisionInput,
    idempotency_key: str,
    *,
    commit: bool = True,
) -> ReviewDecision:
    replay = reserve_idempotency(
        db,
        actor,
        "claim.review_decision",
        claim.id,
        idempotency_key,
        payload.model_dump(mode="json"),
    )
    if replay.response_body is not None:
        decision = db.get(ReviewDecision, replay.response_body["id"])
        if decision is None:
            raise HTTPException(status_code=409, detail="Review replay is unavailable")
        return decision
    if actor.role != "supervisor":
        raise HTTPException(status_code=403, detail="Only supervisors can decide reviews")
    allowed_states = {"pending_review", "escalated"}
    if payload.decision == "close":
        allowed_states.add("approved_for_progression")
    if claim.status not in allowed_states:
        raise HTTPException(status_code=409, detail="Claim is not awaiting supervisor review")
    if claim.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="Claim revision is stale")
    assessment = db.get(ClaimAssessment, payload.assessment_id)
    previous = db.scalar(select(ReviewDecision).where(
        ReviewDecision.claim_id == claim.id
    ).order_by(ReviewDecision.expected_revision.desc()).limit(1))
    continuation_valid = (
        previous is not None
        and previous.assessment_id == payload.assessment_id
        and previous.expected_revision + 1 == claim.revision
    )
    if (
        assessment is None
        or assessment.claim_id != claim.id
        or (claim.status == "pending_review" and assessment_is_stale(assessment, claim))
        or (claim.status != "pending_review" and not continuation_valid)
    ):
        raise HTTPException(status_code=409, detail="Assessment is unavailable or stale")
    unresolved_exclusion = any(
        rule.get("outcome") == "excluded"
        for rule in assessment.result.get("rule_results", [])
    )
    if (
        payload.decision == "approve_for_progression"
        and unresolved_exclusion
        and not payload.override
    ):
        raise HTTPException(
            status_code=422,
            detail="Approval despite an exclusion finding requires a justified override",
        )
    if payload.override and not payload.override_details:
        raise HTTPException(status_code=422, detail="Override rationale is required")
    if not payload.override and payload.override_details:
        raise HTTPException(status_code=422, detail="Override details require override=true")
    if payload.decision == "return_for_information" and not payload.information_checklist:
        raise HTTPException(status_code=422, detail="Information checklist is required")

    decision = ReviewDecision(
        claim_id=claim.id,
        assessment_id=assessment.id,
        expected_revision=claim.revision,
        decision=payload.decision,
        rationale=payload.rationale,
        override_details=payload.override_details if payload.override else None,
        actor_id=actor.id,
    )
    claim.status = {
        "approve_for_progression": "approved_for_progression",
        "return_for_information": "returned_for_information",
        "escalate": "escalated",
        "close": "closed",
    }[payload.decision]
    claim.revision += 1
    db.add(decision)
    db.flush()
    if payload.decision == "return_for_information":
        db.add(
            EvidenceRequest(
                claim_id=claim.id,
                requested_by=actor.id,
                checklist=payload.information_checklist,
                reason=payload.rationale,
            )
        )
    record_claim_revision(db, claim, actor)
    db.add(
        AuditEvent(
            actor_id=actor.id,
            claim_id=claim.id,
            operation="claim.review_decided",
            reason=payload.rationale,
            details={
                "decision_id": decision.id,
                "assessment_id": assessment.id,
                "decision": payload.decision,
                "override": payload.override,
            },
        )
    )
    db.flush()
    replay.response_body = ReviewDecisionRead.model_validate(decision).model_dump(mode="json")
    if commit:
        db.commit()
    return decision


def assessment_is_stale(assessment: ClaimAssessment, claim: Claim) -> bool:
    return assessment.claim_revision != claim.revision
