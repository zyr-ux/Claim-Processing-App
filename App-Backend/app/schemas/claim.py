from datetime import date, datetime, time
from enum import StrEnum
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)


class ClaimStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    VALIDATING = "validating"
    PENDING_INFORMATION = "pending_information"
    UNDER_ASSESSMENT = "under_assessment"
    PENDING_REVIEW = "pending_review"
    APPROVED_FOR_PROGRESSION = "approved_for_progression"
    RETURNED_FOR_INFORMATION = "returned_for_information"
    ESCALATED = "escalated"
    CLOSED = "closed"


IncidentType = Literal["collision", "theft"]


class EvidenceCategory(StrEnum):
    OTHER = "other"
    FRONT_OR_OVERALL = "front_or_overall"
    DAMAGE_CLOSEUP = "damage_closeup"
    SIDE_OR_OPPOSITE = "side_or_opposite"
    POLICY_SCHEDULE = "policy_schedule"
    POLICE_REPORT = "police_report"
    POLICE_ACKNOWLEDGEMENT = "police_acknowledgement"
    OWNERSHIP_OR_REGISTRATION = "ownership_or_registration"


COLLISION_PHOTOS = (
    EvidenceCategory.FRONT_OR_OVERALL,
    EvidenceCategory.DAMAGE_CLOSEUP,
    EvidenceCategory.SIDE_OR_OPPOSITE,
)


class ClaimInput(BaseModel):
    policy_number: str = Field(min_length=4, max_length=40)
    vehicle_registration: str = Field(min_length=4, max_length=20)
    incident_date: date
    incident_type: IncidentType = "collision"
    incident_time: time
    incident_description: str = Field(min_length=20, max_length=4000)
    incident_location: str = Field(min_length=3, max_length=300)
    driver_name: str = Field(min_length=2, max_length=120)
    driver_license_number: str | None = Field(default=None, max_length=80)
    third_party_involved: bool = False
    police_report_required: bool = Field(
        default=False,
        description="True if legally required or third-party injury/property damage is reported.",
    )
    third_party_contact: str | None = Field(default=None, max_length=300)

    @field_validator(
        "policy_number", "vehicle_registration", "driver_name", mode="before"
    )
    @classmethod
    def normalize_text(cls, value: str | None, info: ValidationInfo) -> str | None:
        if not isinstance(value, str):
            return value
        value = value.strip()
        return value.upper() if info.field_name == "vehicle_registration" else value


class ClaimCreate(ClaimInput):
    pass


class ClaimUpdate(BaseModel):
    expected_revision: int = Field(ge=1)
    policy_number: str | None = Field(default=None, min_length=4, max_length=40)
    vehicle_registration: str | None = Field(default=None, min_length=4, max_length=20)
    incident_date: date | None = None
    incident_type: IncidentType | None = None
    incident_time: time | None = None
    incident_description: str | None = Field(
        default=None, min_length=20, max_length=4000
    )
    incident_location: str | None = Field(default=None, min_length=3, max_length=300)
    driver_name: str | None = Field(default=None, min_length=2, max_length=120)
    driver_license_number: str | None = Field(default=None, max_length=80)
    third_party_involved: bool | None = None
    police_report_required: bool | None = None
    third_party_contact: str | None = Field(default=None, max_length=300)

    @field_validator(
        "policy_number", "vehicle_registration", "driver_name", mode="before"
    )
    @classmethod
    def normalize_text(cls, value: str | None, info: ValidationInfo) -> str | None:
        if not isinstance(value, str):
            return value
        value = value.strip()
        return value.upper() if info.field_name == "vehicle_registration" else value

    @model_validator(mode="after")
    def require_patch_fields(self) -> "ClaimUpdate":
        provided_fields = self.model_fields_set - {"expected_revision"}
        if not provided_fields:
            raise ValueError("At least one claim field must be provided")
        required_values = provided_fields - {
            "driver_license_number",
            "third_party_contact",
        }
        if any(getattr(self, field) is None for field in required_values):
            raise ValueError("Required claim fields cannot be null")
        return self


class ClaimRead(ClaimInput):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: ClaimStatus
    revision: int
    review_flags: list[str]
    claimant_id: str
    assigned_adjuster_id: str | None
    created_at: datetime
    updated_at: datetime


class ClaimPage(BaseModel):
    items: list[ClaimRead]
    next_cursor: str | None


class ClaimPolicyOption(BaseModel):
    id: str
    policy_number: str
    vehicle_registration: str
    effective_from: date
    effective_to: date
    version: str

    model_config = ConfigDict(from_attributes=True)


class SubmitClaim(BaseModel):
    expected_revision: int = Field(ge=1)


class ClaimDeleteInput(BaseModel):
    expected_revision: int = Field(ge=1)


class ClaimResponseInput(BaseModel):
    expected_revision: int = Field(ge=1)
    response_text: str = Field(min_length=3, max_length=4000)


class AssignmentInput(BaseModel):
    adjuster_id: str
    expected_revision: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=1000)


class EvidenceRequestInput(BaseModel):
    expected_revision: int = Field(ge=1)
    checklist: str = Field(min_length=3, max_length=4000)
    reason: str = Field(min_length=3, max_length=1000)
    due_at: datetime | None = None


class EvidenceRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    claim_id: str
    checklist: str
    reason: str | None
    response_text: str | None
    status: str
    created_at: datetime
    due_at: datetime | None = None


class EvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    claim_id: str
    original_name: str
    category: EvidenceCategory
    content_type: str
    size_bytes: int
    sha256: str
    created_at: datetime


class EvidenceDeleteInput(BaseModel):
    expected_revision: int = Field(ge=1)


class TimelineEvent(BaseModel):
    operation: str
    actor_id: str | None
    reason: str | None
    created_at: datetime
