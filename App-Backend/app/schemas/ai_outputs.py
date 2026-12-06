from typing import Literal

import re

from pydantic import BaseModel, Field, field_validator


class VisualDamageObservation(BaseModel):
    image_id: str = Field(min_length=1, max_length=36)
    component: str = Field(min_length=1, max_length=120)
    damage_type: str = Field(min_length=1, max_length=120)
    severity: Literal["minor", "moderate", "severe", "unclear"]
    visible_evidence: str = Field(min_length=5, max_length=500)
    uncertainty: str = Field(max_length=500)
    hidden_damage_assessed: bool = Field(default=False, strict=True)

    @field_validator("hidden_damage_assessed")
    @classmethod
    def reject_hidden_damage_assessment(cls, value: bool) -> bool:
        if value:
            raise ValueError("Hidden damage must not be assessed")
        return value

    @field_validator("component", "damage_type")
    @classmethod
    def reject_hidden_damage_claims(cls, value: str) -> str:
        forbidden_claim = re.compile(
            r"\b(hidden|internal|structural|mechanical|electrical|chassis|airbag|sensor)\s+"
            r"(damage|failure|issue|problem)\b",
            re.IGNORECASE,
        )
        if forbidden_claim.search(value):
            raise ValueError("Observation must describe visible damage only")
        return value


class DamageAnalysis(BaseModel):
    observations: list[VisualDamageObservation] = Field(max_length=30)
    overall_limitations: list[str] = Field(max_length=20)
    request_more_images: bool
    rationale: str = Field(max_length=1000)


class PolicyCitation(BaseModel):
    policy_id: str
    version: str
    source_sha256: str
    section: str
    page_number: int = Field(ge=1)
    excerpt: str


class AssessmentNarrativeFields(BaseModel):
    plain_language_summary: str = Field(max_length=2000)
    facts_used: list[str] = Field(max_length=30)
    unresolved_questions: list[str] = Field(max_length=30)
    next_action: Literal["provide_information", "adjuster_review", "supervisor_review", "no_action"]


class AssessmentNarrative(AssessmentNarrativeFields):
    citations: list[PolicyCitation] = Field(max_length=10)


class AssessmentNarrativeWithCitationIds(AssessmentNarrativeFields):
    citation_ids: list[str] = Field(max_length=10)
