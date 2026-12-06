import base64
import hashlib
import io
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from app.api.dependencies import Actor
from app.api.routes.health import migration_heads
from app.core.config import get_settings
from app.db.models import PolicySource, ReferenceImportJob, User
from app.db.session import create_session_factory
from app.repositories.claims import search_policy_chunks
from app.seed_demo import seed_demo
from app.services.ingestion import extract_canonical_policy
from app.services import ai_jobs
from app.tools.registry import TOOL_REGISTRY, model_tool_manifest


API = os.getenv("CLAIMS_TEST_API")
pytestmark = pytest.mark.skipif(not API, reason="Requires an isolated Compose test stack")
PASSWORD = "synthetic-acceptance-password"


def call(client, method, path, status=200, *, key=None, **kwargs):
    response = client.request(
        method, path, headers={"Idempotency-Key": key or uuid4().hex}, **kwargs,
    )
    assert response.status_code == status, (method, path, response.status_code, response.text)
    if response.content and response.headers.get("content-type") == "application/json":
        return response.json()
    return response.content


@pytest.fixture
def actors(monkeypatch):
    run_id = uuid4().hex[:12]
    roles = {"owner": "claimant", "other": "claimant", "handler": "adjuster",
             "supervisor": "supervisor", "admin": "reference_admin"}
    emails = {name: f"{name}-{run_id}@example.test" for name in roles}
    policy = {
        "id": str(uuid4()), "insurer_id": run_id, "policy_number": f"SYN-{run_id}",
        "vehicle_registration": "SYN1234", "named_insured": "Synthetic Owner",
        "effective_from": "2026-01-01", "effective_to": "2026-12-31",
    }
    alternate = {**policy, "id": str(uuid4()), "version": "2.0", "active": False}
    unrelated = {**policy, "id": str(uuid4()), "policy_number": f"SYN-OTHER-{run_id}"}
    monkeypatch.setenv("SEED_POLICIES_JSON", json.dumps([policy, alternate, unrelated]))
    monkeypatch.setenv("SEED_USERS_JSON", json.dumps([
        {"email": emails[name], "password": PASSWORD, "role": role,
         "insurer_id": run_id, "full_name": f"Synthetic {name.title()}"}
        for name, role in roles.items()
    ]))
    seed_demo()
    engine, db_sessions = create_session_factory(get_settings().database_url)
    try:
        with db_sessions() as db:
            user_ids = dict(db.execute(select(User.email, User.id).where(User.email.in_(emails.values()))).all())
    finally:
        engine.dispose()
    clients = {name: httpx.Client(base_url=API, timeout=30) for name in roles}
    try:
        for name, client in clients.items():
            session = call(client, "POST", "sessions",
                           json={"email": emails[name], "password": PASSWORD})
            client.headers["X-CSRF-Token"] = session["csrf_token"]
        yield clients, user_ids[emails["handler"]], policy, (alternate, unrelated)
    finally:
        for client in clients.values():
            client.close()


def job(client, path, **kwargs):
    queued = call(client, "POST", path, 202, **kwargs)
    for _ in range(240):
        current = call(client, "GET", f"admin/import-jobs/{queued['id']}")
        if current["status"] not in {"queued", "running"}:
            assert current["status"] == "succeeded", current
            return current
        time.sleep(1)
    pytest.fail(f"Import job timed out: {queued['id']}")


def test_claim_reference_and_review_gates(actors, monkeypatch):
    clients, adjuster_id, policy, other_policies = actors
    owner, other, handler = (clients[name] for name in ("owner", "other", "handler"))
    supervisor, admin = clients["supervisor"], clients["admin"]
    call(owner, "GET", "ready")
    draft = {
        "policy_number": policy["policy_number"], "vehicle_registration": "SYN1234",
        "incident_date": "2026-01-01", "incident_time": "09:30:00",
        "incident_location": "Synthetic City", "driver_name": "Synthetic Owner",
        "driver_license_number": "SYN-LICENCE",
        "incident_description": "Synthetic collision causing front bumper damage.",
    }
    missing_csrf = owner.post("claims", json=draft, headers={
        "X-CSRF-Token": "", "Idempotency-Key": uuid4().hex,
    })
    assert missing_csrf.status_code == 403
    created = call(owner, "POST", "claims", 201, key="create-claim", json=draft)
    assert call(owner, "POST", "claims", 201, key="create-claim", json=draft) == created
    assert len(call(owner, "GET", "claims")["items"]) == 1
    claim = f"claims/{created['id']}"
    for client in (other, handler):
        call(client, "GET", claim, 404)
    call(admin, "GET", claim, 403)
    call(other, "PATCH", claim, 404,
         json={"expected_revision": 1, "incident_location": "Other location"})

    def revision():
        return {"expected_revision": call(owner, "GET", claim)["revision"]}

    with ThreadPoolExecutor(max_workers=2) as pool:
        changes = list(pool.map(
            lambda location: owner.patch(claim, json={
                "expected_revision": created["revision"], "incident_location": location,
            }, headers={"Idempotency-Key": uuid4().hex}).status_code,
            ["Location one", "Location two"],
        ))
    assert sorted(changes) == [200, 409]

    photo = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(photo, "PNG")
    png = photo.getvalue()
    call(owner, "POST", f"{claim}/evidence", 422, files={"upload": ("bad.png", b"not a png")})
    evidence = {}
    categories = ("front_or_overall", "damage_closeup", "side_or_opposite", "policy_schedule")
    for shade, category in enumerate(categories):
        photo = io.BytesIO()
        Image.new("RGB", (20, 20), (shade * 60, 0, 0)).save(photo, "PNG")
        evidence[category] = call(owner, "POST", f"{claim}/evidence", 201,
                                  files={"upload": (f"{category}.png", photo.getvalue())},
                                  data={"category": category})["id"]
        if category == "damage_closeup":
            png = photo.getvalue()
    download = f"{claim}/evidence/{evidence['damage_closeup']}/download"
    assert call(owner, "GET", download) == png
    call(other, "GET", download, 404)
    assert call(owner, "POST", f"{claim}/submit", json=revision())["status"] == "under_assessment"
    call(supervisor, "POST", f"{claim}/assign", json={
        **revision(), "adjuster_id": adjuster_id, "reason": "Synthetic assignment",
    })
    req = call(handler, "POST", f"{claim}/evidence-requests", 201, json={
        **revision(), "checklist": "Clarify direction of impact", "reason": "Assess collision",
    })
    call(owner, "POST", f"{claim}/submit", 409, json=revision())
    call(owner, "POST", f"{claim}/responses/{req['id']}", 204,
         json={**revision(), "response_text": "Vehicle was stationary."})
    assert call(owner, "POST", f"{claim}/submit", json=revision())["status"] == "under_assessment"
    assert call(owner, "GET", f"{claim}/timeline")
    theft = call(owner, "POST", "claims", 201, json={**draft, "incident_type": "theft"})
    theft_path = f"claims/{theft['id']}"
    theft_submission = call(owner, "POST", f"{theft_path}/submit",
                            json={"expected_revision": theft["revision"]})
    assert theft_submission["status"] == "pending_information"
    checklist = call(owner, "GET", f"{theft_path}/evidence-requests")[0]["checklist"]
    assert "Police acknowledgement" in checklist and "Proof of ownership" in checklist
    restart_record = os.getenv("CLAIMS_RESTART_RECORD")
    if restart_record:
        account = call(owner, "GET", "sessions/current")
        Path(restart_record).write_text(json.dumps({
            "email": account["email"], "claim": claim, "download": download,
            "sha256": hashlib.sha256(png).hexdigest(),
        }))
    print("M1 API journey, cross-role denial, retry, revision race and private evidence passed")

    rate_file = Path("data/repair_data/SYNTHETIC_REPAIR_RATE_CARD.csv")
    rate_args = {"files": {"file": (rate_file.name, rate_file.read_bytes())},
                 "data": {"name": "Acceptance rate card"}}
    rate = job(admin, "admin/rate-cards/imports", key="rate-import", **rate_args)
    assert job(admin, "admin/rate-cards/imports", key="rate-import", **rate_args)["id"] == rate["id"]
    rate_id = rate["result"]["rate_card_version_id"]
    verify_import_recovery(admin, rate_file, rate_id)
    job(admin, f"admin/rate-cards/{rate_id}/activate")

    verify_assessment_job_failures(monkeypatch, created["id"], adjuster_id, revision()["expected_revision"])
    review(client=supervisor, handler=handler, owner=owner, claim=claim,
           claim_id=created["id"], revision=revision, photo_id=evidence["damage_closeup"])
    document = Path(os.environ["CLAIMS_TEST_PLAN"])
    verify_retrieval(admin, owner, claim, policy, other_policies, document)
    claim_status = call(owner, "GET", claim)["status"]
    queued = call(owner, "POST", f"{claim}/chat", 202,
                  json={"question": "What does the policy say about late reporting?"})
    for _ in range(90):
        completed = call(owner, "GET", f"claims/jobs/{queued['id']}")
        if completed["status"] not in {"queued", "running"}:
            break
        time.sleep(1)
    assert completed["status"] == "failed"
    assert completed["error_code"] == "provider_unconfigured"
    assert completed["result"] is None
    assert call(owner, "GET", claim)["status"] == claim_status
    print("M4 unconfigured-provider job failed closed without publishing or moving the claim")


def verify_assessment_job_failures(monkeypatch, claim_id, actor_id, revision):
    from sqlalchemy import func

    from app.db.models import Claim, ClaimAssessment

    engine, sessions = create_session_factory(get_settings().database_url)
    try:
        with sessions.begin() as db:
            job = ReferenceImportJob(
                actor_id=actor_id, claim_id=claim_id, claim_revision=revision,
                kind="assessment", idempotency_key=uuid4().hex,
                status="running", started_at=datetime.now(UTC),
                input_data={"expected_revision": revision},
            )
            db.add(job)
            db.flush()
            job_id = job.id

        def timeout(*args):
            raise TimeoutError()

        with monkeypatch.context() as patch:
            patch.setattr(ai_jobs, "_propose_assessment", timeout)
            ai_jobs._run_locked(sessions, job_id)
        with sessions.begin() as db:
            job = db.get(ReferenceImportJob, job_id)
            assert (job.status, job.error_code, job.result) == ("queued", "provider_unavailable", None)
            job.status = "running"

        publish = ai_jobs._publish_assessment
        assessment_staged = False

        def fail_after_publish(*args):
            nonlocal assessment_staged
            assessment_staged = "assessment_id" in publish(*args)
            raise RuntimeError("Fixture failure before job completion")

        with monkeypatch.context() as patch:
            patch.setattr(ai_jobs, "_propose_assessment", lambda *args: {"proposal": {}})
            patch.setattr(ai_jobs, "_publish_assessment", fail_after_publish)
            ai_jobs._run_locked(sessions, job_id)
        assert assessment_staged
        with sessions() as db:
            job = db.get(ReferenceImportJob, job_id)
            claim = db.get(Claim, claim_id)
            assert (job.status, job.result) == ("failed", None)
            assert (claim.status, claim.revision) == ("under_assessment", revision)
            assert db.scalar(select(func.count()).select_from(ClaimAssessment).where(
                ClaimAssessment.claim_id == claim_id
            )) == 0
    finally:
        engine.dispose()


def verify_import_recovery(admin, rate_file, rate_id):
    email = call(admin, "GET", "sessions/current")["email"]
    engine, sessions = create_session_factory(get_settings().database_url)
    try:
        with sessions.begin() as db:
            actor_id = db.scalar(select(User.id).where(User.email == email))
            interrupted = ReferenceImportJob(
                actor_id=actor_id, kind="rate_card", idempotency_key=uuid4().hex,
                status="running", attempts=1,
                started_at=datetime.now(UTC) - timedelta(minutes=3),
                input_data={"name": "Acceptance rate card", "source_name": rate_file.name,
                            "contents": base64.b64encode(rate_file.read_bytes()).decode()},
            )
            db.add(interrupted)
            db.flush()
            path = f"admin/import-jobs/{interrupted.id}"
        for _ in range(25):
            current = call(admin, "GET", path)
            if current["status"] == "succeeded":
                assert current["attempts"] == 2
                assert current["result"]["rate_card_version_id"] == rate_id
                return
            time.sleep(1)
        pytest.fail(f"Interrupted import was not recovered: {current}")
    finally:
        engine.dispose()


def test_restart_persistence():
    record = os.getenv("CLAIMS_VERIFY_RESTART")
    if not record:
        pytest.skip("Run after restarting API and database with a recorded claim")
    persisted = json.loads(Path(record).read_text())
    with httpx.Client(base_url=API, timeout=30) as owner:
        session = call(owner, "POST", "sessions", json={
            "email": persisted["email"], "password": PASSWORD,
        })
        owner.headers["X-CSRF-Token"] = session["csrf_token"]
        assert call(owner, "GET", persisted["claim"])["status"] in {"under_assessment", "closed"}
        assert hashlib.sha256(call(owner, "GET", persisted["download"])).hexdigest() == persisted["sha256"]
        cookie = owner.cookies.get("claim_session")
        call(owner, "DELETE", "sessions/current", 204)
        owner.cookies.set("claim_session", cookie)
        call(owner, "GET", persisted["claim"], 401)


def test_readiness_rejects_missing_dependencies():
    empty_database = os.getenv("CLAIMS_TEST_EMPTY_DB")
    if not empty_database:
        pytest.skip("Requires a disposable, unmigrated database")
    from app.main import create_app

    settings = get_settings()
    url = make_url(settings.database_url).set(database=empty_database)
    test_settings = settings.model_copy(update={"database_url": url.render_as_string(hide_password=False)})
    app = create_app(test_settings)
    probe = TestClient(app, base_url="http://localhost")
    try:
        response = probe.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json()["checks"]["migration"] == "not_current"
        with app.state.engine.begin() as connection:
            connection.execute(text("CREATE TABLE alembic_version (version_num varchar(128))"))
            for head in migration_heads():
                connection.execute(text("INSERT INTO alembic_version VALUES (:head)"), {"head": head})
        response = probe.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json()["checks"] == {
            "database": "ok", "migration": "ok", "vector_extension": "not_configured",
            "vector_schema": "not_configured",
        }
        with app.state.engine.begin() as connection:
            connection.execute(text("CREATE EXTENSION vector"))
            connection.execute(text("CREATE TABLE policy_chunks (embedding vector(3))"))
        response = probe.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json()["checks"]["vector_extension"] == "ok"
        assert response.json()["checks"]["vector_schema"] == "not_configured"
    finally:
        app.state.engine.dispose()

    unreachable_url = url.set(host="127.0.0.1", port=1)
    unavailable = create_app(settings.model_copy(
        update={"database_url": unreachable_url.render_as_string(hide_password=False)},
    ))
    try:
        probe = TestClient(unavailable, base_url="http://localhost")
        assert probe.get("/api/v1/health").status_code == 200
        response = probe.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json()["checks"]["database"] == "unavailable"
    finally:
        unavailable.state.engine.dispose()


def review(client, handler, owner, claim, claim_id, revision, photo_id):
    assert len(TOOL_REGISTRY) == 12
    manifest = {tool["name"] for tool in model_tool_manifest()}
    assert "create_review_decision" not in manifest
    note = {"idempotency_key": uuid4().hex,
            "arguments": {"claim_id": claim_id, "content": "Synthetic note", "audience": "internal"}}
    confirmation = call(handler, "POST", "tools/add_claim_note/confirm", json=note)
    confirmed = {**note, "confirmation_token": confirmation["confirmation_token"]}
    call(handler, "POST", "tools/add_claim_note/execute", 403, json={
        **confirmed, "arguments": {**note["arguments"], "content": "Different text"},
    })
    result = call(handler, "POST", "tools/add_claim_note/execute", json=confirmed)
    assert call(handler, "POST", "tools/add_claim_note/execute", json=confirmed) == result
    inputs = {**revision(), "repair_items": [
        {"item_code": item, "quantity": "1", "evidence_ids": [photo_id]}
        for item in ("BUMP-F", "LAMP-F")
    ]}
    path = f"{claim}/assessments"
    assessment = call(handler, "POST", path, 201, key="assessment", json=inputs)
    assert call(handler, "POST", path, 201, key="assessment", json=inputs) == assessment
    assert len(call(handler, "GET", path)) == 1
    estimate = assessment["result"]["estimate"]
    assert Decimal(estimate["training_tax"]) == Decimal("4100.40")
    assert Decimal(estimate["total_excess_applied_once"]) == 5000
    assert estimate["remaining_limit"] is None and estimate["indicative_net"] is None
    assert estimate["is_settlement_offer"] is False

    decisions = f"{claim}/review-decisions"
    decision = {**revision(), "assessment_id": assessment["id"], "decision": "escalate",
                "rationale": "Synthetic supervisor review"}
    call(handler, "POST", decisions, 403, json=decision)
    call(client, "POST", decisions, 409, json={**decision, "assessment_id": str(uuid4())})
    call(client, "POST", decisions, 422, json={**decision, "override": True})
    call(client, "POST", decisions, 201, json={
        **decision, "decision": "return_for_information", "information_checklist": "Confirm permitted use",
    })
    request = next(item for item in call(owner, "GET", f"{claim}/evidence-requests")
                   if item["status"] == "open")
    call(owner, "POST", f"{claim}/responses/{request['id']}", 204,
         json={**revision(), "response_text": "A verified source confirms paid carriage."})
    call(owner, "POST", f"{claim}/submit", json=revision())
    updated = call(handler, "POST", path, 201, json={
        **inputs, **revision(),
        "verified_facts": [{"fact": "paid_commercial_carriage", "value": True,
                            "evidence_ids": [photo_id]}],
    })
    assert updated["version"] == assessment["version"] + 1
    call(client, "POST", decisions, 409, json={**decision, **revision()})
    decision = {**decision, **revision(), "assessment_id": updated["id"]}
    escalated = call(client, "POST", decisions, 201, key="escalate", json=decision)
    assert call(client, "POST", decisions, 201, key="escalate", json=decision) == escalated
    call(client, "POST", decisions, 409, json=decision)
    approval = {**decision, **revision(), "decision": "approve_for_progression"}
    call(client, "POST", decisions, 422, json=approval)
    call(client, "POST", decisions, 201, json={
        **approval, "override": True, "override_details": "Synthetic justified administrative progression",
    })
    call(client, "POST", decisions, 201, json={**decision, **revision(), "decision": "close"})
    assert call(owner, "GET", claim)["status"] == "closed"
    print("M3 assessment, estimate, tool confirmation, review and stale-revision checks passed")


def verify_retrieval(admin, owner, claim, policy, other_policies, document):
    source_text, source_hash = extract_canonical_policy(document)
    args = {"files": {"file": (document.name, document.read_bytes())}}
    path = f"admin/policies/{policy['id']}/imports"
    imported = job(admin, path, key="policy-import", **args)
    assert job(admin, path, **args)["result"] == imported["result"]
    job(admin, f"admin/policies/{policy['id']}/activate")
    for other_policy in other_policies:
        job(admin, f"admin/policies/{other_policy['id']}/imports", **args)
    source_id = imported["result"]["policy_source_id"]
    engine, sessions = create_session_factory(get_settings().database_url)
    try:
        with sessions() as db:
            source = db.scalar(select(PolicySource).where(PolicySource.id == source_id))
            assert source.source_text == source_text and source.sha256 == source_hash
            pages = [page.extract_text() for page in PdfReader(io.BytesIO(source.pdf_bytes)).pages]
            assert source.rendered_sha256 == hashlib.sha256(source.pdf_bytes).hexdigest()
            owner_email = call(owner, "GET", "sessions/current")["email"]
            user_id = db.scalar(select(User.id).where(User.email == owner_email))
            with pytest.raises(ValueError, match="384 dimensions"):
                search_policy_chunks(
                    db, Actor(user_id, "claimant", policy["insurer_id"]),
                    claim_id=claim.split("/")[-1], policy_id=policy["id"], version="1.0",
                    embedding=[1.0],
                )
    finally:
        engine.dispose()
    ranks = []
    for question, section in [
        ("How much deductible applies once per claim?", "Excess and limits"),
        ("Which police document is necessary for theft?", "Evidence checklist"),
        ("What is the claim reporting deadline?", "Cover period and reporting"),
        ("Is ordinary wear and tear excluded?", "Exclusions"),
    ]:
        results = call(owner, "POST", f"{claim}/policy/search", json={"question": question})
        assert results
        for hit in results:
            citation = hit["citation"]
            assert citation["policy_id"] == policy["id"] and citation["version"] == "1.0"
            assert citation["source_sha256"] == source_hash
            assert citation["section"] in pages[citation["page_number"] - 1]
        ranks.append(next((i for i, hit in enumerate(results, 1)
                           if hit["citation"]["section"] == section), 0))
    print(f"M2 Recall@5={sum(bool(rank) for rank in ranks) / len(ranks):.3f}, "
          f"MRR@5={sum(1 / rank for rank in ranks if rank) / len(ranks):.3f}")
