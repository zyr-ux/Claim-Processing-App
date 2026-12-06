from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.db.models import (
    AuditEvent,
    Claim,
    ClaimAssessment,
    Evidence,
    Policy,
    RateCardItem,
    RateCardVersion,
    User,
)
from app.repositories.claims import get_scoped_claim
from app.schemas.assessment import AssessmentInput
from app.services.claim_validation import validate_submission
from app.services.coverage_rules import (
    assess_coverage,
    calculate_deductible,
    calculate_remaining_limit,
    review_flags,
)
from app.services.estimate import calculate_estimate
from app.services.idempotency import reserve_idempotency
from app.services.revisions import record_claim_revision


def create_assessment(
    db: Session,
    actor: Actor,
    claim_id: str,
    payload: AssessmentInput,
    idempotency_key: str,
    *,
    commit: bool = True,
    assessment_support: dict[str, Any] | None = None,
) -> ClaimAssessment | dict:
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    if actor.role != "adjuster":
        raise HTTPException(status_code=403, detail="Only assigned adjusters can assess claims")
    replay = reserve_idempotency(
        db,
        actor,
        "claim.assess",
        claim.id,
        idempotency_key,
        payload.model_dump(mode="json"),
    )
    if replay.response_body is not None:
        if replay.response_body.get("status") == "pending_information":
            return replay.response_body
        existing = db.get(ClaimAssessment, replay.response_body["id"])
        if existing is None:
            raise HTTPException(status_code=409, detail="Assessment replay is unavailable")
        return existing
    if claim.status != "under_assessment":
        raise HTTPException(status_code=409, detail="Claim is not ready for assessment")
    if claim.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="Claim revision is stale")

    claimant = db.get(User, claim.claimant_id)
    policy = db.get(Policy, claim.policy_id) if claim.policy_id else None
    if claimant is None or policy is None:
        raise HTTPException(status_code=409, detail="Claim policy schedule is unavailable")
    evidence_ids = sorted(
        db.scalars(select(Evidence.id).where(Evidence.claim_id == claim.id)).all()
    )
    required_evidence = {
        evidence_id
        for fact in payload.verified_facts
        for evidence_id in fact.evidence_ids
    } | {
        evidence_id
        for item in payload.repair_items
        for evidence_id in item.evidence_ids
    }
    if payload.payment_history_evidence_id:
        required_evidence.add(payload.payment_history_evidence_id)
    if not required_evidence.issubset(set(evidence_ids)):
        raise HTTPException(status_code=422, detail="Assessment evidence must belong to this claim")
    repair_evidence_ids = {
        evidence_id
        for item in payload.repair_items
        for evidence_id in item.evidence_ids
    }
    image_evidence_ids = (
        set(
            db.scalars(
                select(Evidence.id).where(
                    Evidence.claim_id == claim.id,
                    Evidence.id.in_(repair_evidence_ids),
                    Evidence.content_type.in_(["image/jpeg", "image/png"]),
                )
            ).all()
        )
        if repair_evidence_ids
        else set()
    )
    if not repair_evidence_ids.issubset(image_evidence_ids):
        raise HTTPException(status_code=422, detail="Repair observations must cite claim image evidence")

    facts: dict[str, Any] = {
        "named_insured": claimant.full_name,
        "vehicle_registration": claim.vehicle_registration,
        "incident_date": claim.incident_date,
        "incident_type": claim.incident_type,
        "reported_date": (claim.submitted_at or datetime.now(UTC)).astimezone(
            ZoneInfo("Asia/Kolkata")
        ).date(),
        "third_party_involved": claim.third_party_involved,
        "policy_data_conflict": "conflicting_policy_data" in claim.review_flags,
        "previous_paid_own_damage": payload.previous_paid_own_damage,
    }
    provenance = {}
    conflicts = set()
    for verified in payload.verified_facts:
        if verified.fact in facts and facts[verified.fact] != verified.value:
            conflicts.add(verified.fact)
            facts[verified.fact] = None
            continue
        if verified.fact not in conflicts:
            facts[verified.fact] = verified.value
            provenance[verified.fact] = sorted(set(verified.evidence_ids))
    if conflicts:
        facts["policy_data_conflict"] = True
    if payload.payment_history_evidence_id:
        provenance["previous_paid_own_damage"] = [payload.payment_history_evidence_id]

    policy_facts = {
        "vehicle_registration": policy.vehicle_registration,
        "named_insured": policy.named_insured,
        "effective_from": policy.effective_from,
        "effective_to": policy.effective_to,
        "use_type": policy.use_type,
        "voluntary_excess_paise": policy.voluntary_excess_paise,
        "young_driver_excess": policy.young_driver_excess,
        "period_limit": Decimal(policy.period_limit_paise) / Decimal(100),
        "version": policy.version,
    }
    rule_results = assess_coverage(facts, policy_facts)
    validation = validate_submission(
        db, claim, claimant, claim.submitted_at or datetime.now(UTC)
    )
    if validation.missing:
        from app.db.models import EvidenceRequest
        claim.status = "pending_information"
        claim.revision += 1
        db.add(EvidenceRequest(claim_id=claim.id, requested_by=actor.id,
                               checklist="; ".join(validation.missing),
                               reason="Assessment completeness validation requires additional evidence"))
        record_claim_revision(db, claim, actor)
        db.add(AuditEvent(actor_id=actor.id, claim_id=claim.id,
                          operation="claim.information_requested"))
        result = {"status": "pending_information", "missing": validation.missing}
        replay.response_body = result
        if commit:
            db.commit()
        return result
    flags = set(validation.review_flags)
    flags.update(review_flags(facts, policy_facts, rule_results))
    flags.update(f"conflicting_fact:{fact}" for fact in conflicts)

    remaining_limit = calculate_remaining_limit(
        policy_facts["period_limit"], facts["previous_paid_own_damage"]
    )
    deductible = calculate_deductible(policy_facts, facts)
    estimate = None
    rate_card_id = None
    if payload.repair_items:
        active_card = db.scalar(
            select(RateCardVersion).where(RateCardVersion.active.is_(True))
        )
        rates = {}
        if active_card is not None:
            rate_card_id = active_card.id
            for rate in db.scalars(
                select(RateCardItem).where(RateCardItem.version_id == active_card.id)
            ):
                rates[rate.item_code] = {
                    "parts_inr": rate.parts_inr,
                    "labour_hours": rate.labour_hours,
                    "labour_rate_inr_per_hour": rate.labour_rate_inr_per_hour,
                }
        estimate_items = [
            {"item_code": item.item_code, "quantity": item.quantity, "visible_damage": True}
            for item in payload.repair_items
        ]
        estimate = calculate_estimate(
            estimate_items,
            rates,
            standard_excess=deductible["standard_excess"],
            voluntary_excess=deductible["voluntary_excess"],
            special_excess=deductible["special_excess"],
            remaining_limit=remaining_limit,
        )
        estimate["rate_card_version_id"] = rate_card_id
        estimate["repair_item_evidence"] = [
            {
                "item_code": item.item_code,
                "evidence_ids": sorted(set(item.evidence_ids)),
            }
            for item in payload.repair_items
        ]
        flags.update(review_flags(facts, policy_facts, rule_results, estimate))

    claim.status = "pending_review"
    claim.revision += 1
    version = (db.scalar(
        select(func.coalesce(func.max(ClaimAssessment.version), 0)).where(
            ClaimAssessment.claim_id == claim.id
        )
    ) or 0) + 1
    result = _json_value(
        {
            "verified_facts": facts,
            "fact_provenance": provenance,
            "rule_results": [rule.__dict__ for rule in rule_results],
            "completeness": {"missing": validation.missing},
            "deductible": deductible,
            "remaining_limit": remaining_limit,
            "estimate": estimate,
            "review_flags": sorted(flags),
            "policy_version": policy.version,
            "rate_card_version_id": rate_card_id,
            "conflicting_facts": sorted(conflicts),
            **({"narrative": assessment_support["narrative"],
                "citations": assessment_support["citations"],
                "visual_observations": assessment_support["visual_observations"]}
               if assessment_support is not None else {}),
        }
    )
    snapshot = ClaimAssessment(
        claim_id=claim.id,
        version=version,
        claim_revision=claim.revision,
        policy_id=policy.id,
        evidence_ids=evidence_ids,
        result=result,
        created_by=actor.id,
    )
    db.add(snapshot)
    db.flush()
    record_claim_revision(db, claim, actor)
    db.add(
        AuditEvent(
            actor_id=actor.id,
            claim_id=claim.id,
            operation="claim.assessed",
            details={"assessment_id": snapshot.id, "version": version, "claim_revision": claim.revision},
        )
    )
    db.flush()
    replay.response_body = {"id": snapshot.id}
    if commit:
        db.commit()
    return snapshot


def assessment_is_stale(assessment: ClaimAssessment, claim: Claim) -> bool:
    return assessment.claim_revision != claim.revision


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value
