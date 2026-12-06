from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


ReviewDecisionType = Literal[
    "approve_for_progression", "return_for_information", "escalate", "close"
]


class ReviewDecisionInput(BaseModel):
    expected_revision: int = Field(ge=1)
    assessment_id: str
    decision: ReviewDecisionType
    rationale: str = Field(min_length=3, max_length=2000)
    override: bool = False
    override_details: str | None = Field(default=None, min_length=3, max_length=2000)
    information_checklist: str | None = Field(default=None, min_length=3, max_length=4000)


class ReviewDecisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    claim_id: str
    assessment_id: str
    expected_revision: int
    decision: ReviewDecisionType
    rationale: str
    override_details: str | None
    actor_id: str
    created_at: datetime
