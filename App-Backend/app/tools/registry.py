from dataclasses import dataclass
from typing import Type

from pydantic import BaseModel

from app.schemas.tools import (
    AddClaimNoteInput,
    AssignClaimInput,
    ClaimIdInput,
    RequestEvidenceInput,
    ReviewDecisionToolInput,
    SearchPolicyInput,
    UpdateStatusInput,
)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: Type[BaseModel]
    roles: frozenset[str]
    writes: bool
    requires_confirmation: bool
    model_callable: bool = True


_READ_ROLES = frozenset({"claimant", "adjuster", "supervisor"})
_HANDLER_ROLES = frozenset({"adjuster", "supervisor"})

TOOL_REGISTRY = {
    spec.name: spec
    for spec in (
        ToolSpec("get_claim", "Read a claim within the authenticated actor's scope.", ClaimIdInput, _READ_ROLES, False, False),
        ToolSpec("list_claim_evidence", "List scoped evidence metadata without returning private bytes.", ClaimIdInput, _READ_ROLES, False, False),
        ToolSpec("validate_claim_completeness", "Evaluate required claim fields and evidence.", ClaimIdInput, frozenset({"adjuster"}), False, False),
        ToolSpec("search_policy_clauses", "Retrieve applicable versioned clauses with page citations.", SearchPolicyInput, _READ_ROLES, False, False),
        ToolSpec("check_policy_coverage", "Read deterministic rule outcomes and review flags.", ClaimIdInput, _HANDLER_ROLES, False, False),
        ToolSpec("calculate_deductible", "Read the claim's deterministic deductible calculation.", ClaimIdInput, _HANDLER_ROLES, False, False),
        ToolSpec("calculate_repair_estimate", "Read the claim's supported indicative repair estimate.", ClaimIdInput, _HANDLER_ROLES, False, False),
        ToolSpec("request_additional_evidence", "Request specific additional evidence with a due date.", RequestEvidenceInput, _HANDLER_ROLES, True, True),
        ToolSpec("update_claim_status", "Move an in-assessment claim to pending information only.", UpdateStatusInput, _HANDLER_ROLES, True, True),
        ToolSpec("assign_claim", "Assign a claim to an eligible insurer adjuster.", AssignClaimInput, frozenset({"supervisor"}), True, True, False),
        ToolSpec("create_review_decision", "Record a reasoned human supervisor decision.", ReviewDecisionToolInput, frozenset({"supervisor"}), True, True, False),
        ToolSpec("add_claim_note", "Add an attributed internal or claimant-visible note.", AddClaimNoteInput, _READ_ROLES, True, True),
    )
}


def model_tool_manifest() -> list[dict]:
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "input_schema": spec.input_model.model_json_schema(),
        }
        for spec in TOOL_REGISTRY.values()
        if spec.model_callable
    ]
