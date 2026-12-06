from app.api.dependencies import Actor
from app.db.models import Claim, ClaimRevision
from sqlalchemy.orm import Session


def record_claim_revision(db: Session, claim: Claim, actor: Actor) -> None:
    db.add(
        ClaimRevision(
            claim_id=claim.id,
            revision=claim.revision,
            actor_id=actor.id,
            snapshot={
                "policy_id": claim.policy_id,
                "policy_number": claim.policy_number,
                "vehicle_registration": claim.vehicle_registration,
                "incident_date": claim.incident_date.isoformat(),
                "incident_type": claim.incident_type,
                "incident_time": claim.incident_time.isoformat(),
                "incident_description": claim.incident_description,
                "incident_location": claim.incident_location,
                "driver_name": claim.driver_name,
                "driver_license_number": claim.driver_license_number,
                "third_party_involved": claim.third_party_involved,
                "police_report_required": claim.police_report_required,
                "third_party_contact": claim.third_party_contact,
                "status": claim.status,
                "assigned_adjuster_id": claim.assigned_adjuster_id,
                "review_flags": list(claim.review_flags or []),
            },
        )
    )
