from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


FactName = Literal[
    "wear_or_gradual",
    "pre_inception_damage",
    "intentional_by_insured",
    "mechanical_breakdown",
    "caused_by_covered_event",
    "paid_commercial_carriage",
    "invalid_licence_for_vehicle",
    "intoxication_established",
    "consequential_loss",
    "loss_of_use",
    "depreciation",
    "routine_maintenance",
    "personal_belongings",
    "young_or_inexperienced_driver",
    "injury_involved",
    "legal_proceedings",
    "poor_evidence",
    "manipulated_evidence",
    "material_model_uncertainty",
    "policy_data_conflict",
]


class VerifiedFactInput(BaseModel):
    fact: FactName
    value: bool
    evidence_ids: list[str] = Field(min_length=1, max_length=20)


class RepairItemInput(BaseModel):
    item_code: str = Field(min_length=1, max_length=40)
    quantity: Decimal = Field(gt=0, max_digits=8, decimal_places=2)
    evidence_ids: list[str] = Field(min_length=1, max_length=20)


class AssessmentInput(BaseModel):
    expected_revision: int = Field(ge=1)
    verified_facts: list[VerifiedFactInput] = Field(default_factory=list, max_length=100)
    repair_items: list[RepairItemInput] = Field(default_factory=list, max_length=100)
    previous_paid_own_damage: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    payment_history_evidence_id: str | None = None

    @model_validator(mode="after")
    def validate_history_pair(self) -> "AssessmentInput":
        if (self.previous_paid_own_damage is None) != (self.payment_history_evidence_id is None):
            raise ValueError("Prior paid history amount and evidence must be provided together")
        return self


class AssessmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    claim_id: str
    version: int
    claim_revision: int
    policy_id: str | None
    evidence_ids: list[str]
    result: dict
    created_by: str
