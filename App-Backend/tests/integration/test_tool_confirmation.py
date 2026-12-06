from uuid import uuid4

from app.tools.registry import TOOL_REGISTRY, model_tool_manifest

from .support import call


def test_tool_confirmation_binds_payload_and_replays(actors, assigned_claim):
    handler = actors[0]["handler"]
    claim_id = assigned_claim[0]["id"]
    assert len(TOOL_REGISTRY) == 12
    manifest = {tool["name"] for tool in model_tool_manifest()}
    assert "create_review_decision" not in manifest
    note = {
        "idempotency_key": uuid4().hex,
        "arguments": {
            "claim_id": claim_id,
            "content": "Synthetic note",
            "audience": "internal",
        },
    }
    confirmation = call(handler, "POST", "tools/add_claim_note/confirm", json=note)
    confirmed = {**note, "confirmation_token": confirmation["confirmation_token"]}
    call(
        handler,
        "POST",
        "tools/add_claim_note/execute",
        403,
        json={
            **confirmed,
            "arguments": {**note["arguments"], "content": "Different text"},
        },
    )
    result = call(handler, "POST", "tools/add_claim_note/execute", json=confirmed)
    assert (
        call(handler, "POST", "tools/add_claim_note/execute", json=confirmed) == result
    )
