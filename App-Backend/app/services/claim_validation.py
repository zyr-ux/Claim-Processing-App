from dataclasses import dataclass
from datetime import datetime
from itertools import combinations
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Claim, Evidence, Policy, User
from app.schemas.claim import COLLISION_PHOTOS, EvidenceCategory


@dataclass
class SubmissionValidation:
    policy_id: str | None
    missing: list[str]
    review_flags: list[str]


def validate_submission(
    db: Session, claim: Claim, claimant: User, now: datetime
) -> SubmissionValidation:
    policies = list(
        db.scalars(
            select(Policy).where(
                Policy.policy_number == claim.policy_number,
                Policy.insurer_id == claimant.insurer_id,
                Policy.active.is_(True),
            )
        )
    )
    applicable = [
        policy
        for policy in policies
        if policy.effective_from <= claim.incident_date <= policy.effective_to
    ]
    matching = [
        policy
        for policy in applicable or policies
        if policy.vehicle_registration.strip().upper() == claim.vehicle_registration
        and policy.named_insured.strip().casefold()
        == claimant.full_name.strip().casefold()
    ]
    missing = []
    review_flags = []
    if not matching:
        missing.append("Verify the policy number, scheduled vehicle and named insured")
    if len(applicable) > 1:
        review_flags.append("ambiguous_policy_schedule")
    if policies and not applicable:
        review_flags.append("incident_outside_policy_period")
    if (
        now.astimezone(ZoneInfo("Asia/Kolkata")).date() - claim.incident_date
    ).days > 30:
        review_flags.append("late_notice")
    if claim.third_party_involved:
        review_flags.append("third_party_involvement")
    if claim.police_report_required:
        review_flags.append("police_report_required")

    documents = set()
    photos: dict[EvidenceCategory, set[str]] = {
        category: set() for category in COLLISION_PHOTOS
    }
    for category, content_type, checksum in db.execute(
        select(Evidence.category, Evidence.content_type, Evidence.sha256).where(
            Evidence.claim_id == claim.id
        )
    ):
        if category in photos and content_type in {"image/jpeg", "image/png"}:
            photos[EvidenceCategory(category)].add(checksum)
        elif category not in COLLISION_PHOTOS:
            documents.add(category)

    if claim.incident_type == "theft":
        mandatory = {
            EvidenceCategory.POLICE_ACKNOWLEDGEMENT: "Police acknowledgement",
            EvidenceCategory.OWNERSHIP_OR_REGISTRATION: "Proof of ownership or registration",
        }
    else:
        mandatory = {EvidenceCategory.POLICY_SCHEDULE: "Policy schedule"}
        if not (claim.driver_license_number or "").strip():
            missing.append("Driver licence details")
        if not has_distinct_photos(photos):
            missing.append(
                "Three distinct exterior photos: front/overall, damage close-up, and side/opposite"
            )
        if claim.police_report_required:
            mandatory[EvidenceCategory.POLICE_REPORT] = "Police report"
    missing.extend(
        label for category, label in mandatory.items() if category not in documents
    )
    policy_id = matching[0].id if len(applicable) == 1 and len(matching) == 1 else None
    return SubmissionValidation(policy_id, missing, review_flags)


def has_distinct_photos(photos: dict[EvidenceCategory, set[str]]) -> bool:
    # Every subset of photo views must have enough distinct files to fill those views.
    return all(
        len(set().union(*views)) >= count
        for count in range(1, len(photos) + 1)
        for views in combinations(photos.values(), count)
    )
