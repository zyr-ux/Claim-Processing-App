from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4


from .support import call


def test_claim_access_and_create_replay(actors, draft):
    clients = actors[0]
    owner, other, handler = (clients[name] for name in ("owner", "other", "handler"))
    admin = clients["admin"]
    missing_csrf = owner.post(
        "claims",
        json=draft,
        headers={
            "X-CSRF-Token": "",
            "Idempotency-Key": uuid4().hex,
        },
    )
    assert missing_csrf.status_code == 403
    created = call(owner, "POST", "claims", 201, key="create-claim", json=draft)
    assert call(owner, "POST", "claims", 201, key="create-claim", json=draft) == created
    call(
        owner,
        "POST",
        "claims",
        409,
        key="create-claim",
        json={**draft, "incident_location": "Changed location"},
    )
    assert [item["id"] for item in call(owner, "GET", "claims")["items"]] == [
        created["id"]
    ]
    claim = f"claims/{created['id']}"
    for client in (other, handler):
        call(client, "GET", claim, 404)
    call(admin, "GET", claim, 403)
    call(
        other,
        "PATCH",
        claim,
        404,
        json={"expected_revision": 1, "incident_location": "Other location"},
    )


def test_concurrent_claim_edits(actors, claim_case):
    owner = actors[0]["owner"]
    created, claim, _ = claim_case
    with ThreadPoolExecutor(max_workers=2) as pool:
        changes = list(
            pool.map(
                lambda location: (
                    owner.patch(
                        claim,
                        json={
                            "expected_revision": created["revision"],
                            "incident_location": location,
                        },
                        headers={"Idempotency-Key": uuid4().hex},
                    ).status_code
                ),
                ["Location one", "Location two"],
            )
        )
    assert sorted(changes) == [200, 409]


def test_information_request_and_resubmission(actors, assigned_claim):
    owner, handler = (actors[0][name] for name in ("owner", "handler"))
    _, claim, revision = assigned_claim
    req = call(
        handler,
        "POST",
        f"{claim}/evidence-requests",
        201,
        json={
            **revision(),
            "checklist": "Clarify direction of impact",
            "reason": "Assess collision",
        },
    )
    call(owner, "POST", f"{claim}/validate", 409, json=revision())
    call(
        owner,
        "POST",
        f"{claim}/responses/{req['id']}",
        204,
        json={**revision(), "response_text": "Vehicle was stationary."},
    )
    assert (
        call(owner, "POST", f"{claim}/validate", json=revision())["status"]
        == "under_assessment"
    )
    assert call(owner, "GET", f"{claim}/timeline")


def test_theft_requires_police_and_ownership_evidence(actors, draft):
    owner = actors[0]["owner"]
    theft = call(owner, "POST", "claims", 201, json={**draft, "incident_type": "theft"})
    theft_path = f"claims/{theft['id']}"
    theft_submission = call(
        owner,
        "POST",
        f"{theft_path}/validate",
        json={"expected_revision": theft["revision"]},
    )
    assert theft_submission["status"] == "pending_information"
    checklist = call(owner, "GET", f"{theft_path}/evidence-requests")[0]["checklist"]
    assert "Police acknowledgement" in checklist and "Proof of ownership" in checklist


def test_revoked_session_cannot_be_reused(actors):
    owner = actors[0]["owner"]
    cookie = owner.cookies.get("claim_session")
    call(owner, "DELETE", "sessions/current", 204)
    owner.cookies.set("claim_session", cookie)
    call(owner, "GET", "claims", 401)
