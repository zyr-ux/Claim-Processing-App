from decimal import Decimal
from uuid import uuid4

import pytest

from .support import call


@pytest.mark.usefixtures("active_rate_card")
def test_assessment_versions_and_supervisor_decisions(
    actors, assigned_claim, uploaded_evidence
):
    clients = actors[0]
    created, claim, revision = assigned_claim
    client, handler, owner = (
        clients[name] for name in ("supervisor", "handler", "owner")
    )
    _claim_id, photo_id = created["id"], uploaded_evidence[0]["damage_closeup"]
    inputs = {
        **revision(),
        "repair_items": [
            {"item_code": item, "quantity": "1", "evidence_ids": [photo_id]}
            for item in ("BUMP-F", "LAMP-F")
        ],
    }
    path = f"{claim}/assess"
    assessment = call(handler, "POST", path, 201, key="assessment", json=inputs)
    assert call(handler, "POST", path, 201, key="assessment", json=inputs) == assessment
    assert len(call(handler, "GET", f"{claim}/assessments")) == 1
    estimate = assessment["result"]["estimate"]
    assert Decimal(estimate["training_tax"]) == Decimal("4100.40")
    assert Decimal(estimate["total_excess_applied_once"]) == 5000
    assert estimate["remaining_limit"] is None and estimate["indicative_net"] is None
    assert estimate["is_settlement_offer"] is False

    decisions = f"{claim}/review-decisions"
    decision = {
        **revision(),
        "assessment_id": assessment["id"],
        "decision": "escalate",
        "rationale": "Synthetic supervisor review",
    }
    call(handler, "POST", decisions, 403, json=decision)
    call(
        client, "POST", decisions, 409, json={**decision, "assessment_id": str(uuid4())}
    )
    call(client, "POST", decisions, 422, json={**decision, "override": True})
    call(
        client,
        "POST",
        decisions,
        201,
        json={
            **decision,
            "decision": "return_for_information",
            "information_checklist": "Confirm permitted use",
        },
    )
    assert call(handler, "GET", decisions)[0]["decision"] == "return_for_information"
    call(owner, "GET", decisions, 403)
    request = next(
        item
        for item in call(owner, "GET", f"{claim}/evidence-requests")
        if item["status"] == "open"
    )
    call(
        owner,
        "POST",
        f"{claim}/responses/{request['id']}",
        204,
        json={
            **revision(),
            "response_text": "A verified source confirms paid carriage.",
        },
    )
    call(owner, "POST", f"{claim}/validate", json=revision())
    updated = call(
        handler,
        "POST",
        path,
        201,
        json={
            **inputs,
            **revision(),
            "verified_facts": [
                {
                    "fact": "paid_commercial_carriage",
                    "value": True,
                    "evidence_ids": [photo_id],
                }
            ],
        },
    )
    assert updated["version"] == assessment["version"] + 1
    call(client, "POST", decisions, 409, json={**decision, **revision()})
    decision = {**decision, **revision(), "assessment_id": updated["id"]}
    escalated = call(client, "POST", decisions, 201, key="escalate", json=decision)
    assert (
        call(client, "POST", decisions, 201, key="escalate", json=decision) == escalated
    )
    call(client, "POST", decisions, 409, json=decision)
    approval = {**decision, **revision(), "decision": "approve_for_progression"}
    call(client, "POST", decisions, 422, json=approval)
    call(
        client,
        "POST",
        decisions,
        201,
        json={
            **approval,
            "override": True,
            "override_details": "Synthetic justified administrative progression",
        },
    )
    call(
        client,
        "POST",
        decisions,
        201,
        json={**decision, **revision(), "decision": "close"},
    )
    assert call(owner, "GET", claim)["status"] == "closed"
    print(
        "M3 assessment, estimate, tool confirmation, review and stale-revision checks passed"
    )
