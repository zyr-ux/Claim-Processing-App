from datetime import UTC, datetime, timedelta


from .support import call


def test_memory_lifecycle_and_scope(actors, claim_case, uploaded_evidence):
    owner, other = (actors[0][name] for name in ("owner", "other"))
    created, _, _ = claim_case
    evidence, _ = uploaded_evidence
    memory_expiry = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    call(
        owner,
        "POST",
        f"memory/claims/{created['id']}",
        403,
        json={
            "key": "vehicle_registration",
            "value": {"registration": "SYN1234"},
            "source_type": "claimant_confirmed",
            "consent_granted": False,
            "expires_at": memory_expiry,
        },
    )
    memory = call(
        owner,
        "POST",
        f"memory/claims/{created['id']}",
        201,
        json={
            "key": "submitted_evidence_refs",
            "value": {"evidence_ids": [evidence["policy_schedule"]]},
            "source_type": "claimant_confirmed",
            "consent_granted": True,
            "expires_at": memory_expiry,
        },
    )
    assert call(owner, "GET", f"memory/claims/{created['id']}")[0]["id"] == memory["id"]
    call(other, "GET", f"memory/claims/{created['id']}", 404)
    call(
        other,
        "PATCH",
        f"memory/{memory['id']}",
        404,
        json={
            "value": {"evidence_ids": [evidence["policy_schedule"]]},
            "source_type": "claimant_confirmed",
            "consent_granted": True,
            "expires_at": memory_expiry,
        },
    )
    correction = {
        "value": {"evidence_ids": [evidence["damage_closeup"]]},
        "source_type": "claimant_confirmed",
        "consent_granted": True,
        "expires_at": memory_expiry,
    }
    corrected = call(owner, "PATCH", f"memory/{memory['id']}", json=correction)
    assert corrected["value"] == correction["value"]
    call(other, "DELETE", f"memory/{memory['id']}", 404)
    call(owner, "DELETE", f"memory/{memory['id']}", 204)
