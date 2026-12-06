from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ClaimIdInput(BaseModel):
    claim_id: str


class SearchPolicyInput(ClaimIdInput):
    question: str = Field(min_length=1, max_length=2000)


class RequestEvidenceInput(ClaimIdInput):
    expected_revision: int = Field(ge=1)
    checklist: str = Field(min_length=3, max_length=4000)
    due_at: datetime | None = None
    reason: str = Field(min_length=3, max_length=1000)


class UpdateStatusInput(RequestEvidenceInput):
    target_status: Literal["pending_information"]


class AssignClaimInput(ClaimIdInput):
    expected_revision: int = Field(ge=1)
    adjuster_id: str
    reason: str = Field(min_length=3, max_length=1000)


class ReviewDecisionToolInput(ClaimIdInput):
    expected_revision: int = Field(ge=1)
    assessment_id: str
    decision: Literal[
        "approve_for_progression", "return_for_information", "escalate", "close"
    ]
    rationale: str = Field(min_length=3, max_length=2000)
    override: bool = False
    override_details: str | None = Field(default=None, min_length=3, max_length=2000)
    information_checklist: str | None = Field(default=None, min_length=3, max_length=4000)


class AddClaimNoteInput(ClaimIdInput):
    content: str = Field(min_length=1, max_length=4000)
    audience: Literal["internal", "claimant"]


ToolInput = (
    ClaimIdInput
    | SearchPolicyInput
    | RequestEvidenceInput
    | UpdateStatusInput
    | AssignClaimInput
    | ReviewDecisionToolInput
    | AddClaimNoteInput
)
