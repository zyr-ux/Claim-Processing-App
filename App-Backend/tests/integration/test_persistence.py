import hashlib
import json
import os
from pathlib import Path

import httpx
import pytest

from .support import API, PASSWORD, call


def test_record_restart_fixture(actors, assigned_claim, uploaded_evidence):
    if not os.getenv("CLAIMS_RESTART_RECORD"):
        pytest.skip("Requires a restart record path")
    owner = actors[0]["owner"]
    _, claim, _ = assigned_claim
    evidence, png = uploaded_evidence
    download = f"{claim}/evidence/{evidence['damage_closeup']}/download"
    assert call(owner, "GET", download) == png
    restart_record = os.getenv("CLAIMS_RESTART_RECORD")
    if restart_record:
        account = call(owner, "GET", "sessions/current")
        Path(restart_record).write_text(
            json.dumps(
                {
                    "email": account["email"],
                    "claim": claim,
                    "download": download,
                    "sha256": hashlib.sha256(png).hexdigest(),
                }
            )
        )


def test_claim_and_evidence_survive_restart():
    record = os.getenv("CLAIMS_VERIFY_RESTART")
    if not record:
        pytest.skip("Run after restarting API and database with a recorded claim")
    persisted = json.loads(Path(record).read_text())
    with httpx.Client(base_url=API, timeout=30) as owner:
        session = call(
            owner,
            "POST",
            "sessions",
            json={
                "email": persisted["email"],
                "password": PASSWORD,
            },
        )
        owner.headers["X-CSRF-Token"] = session["csrf_token"]
        assert call(owner, "GET", persisted["claim"])["status"] in {
            "under_assessment",
            "closed",
        }
        assert (
            hashlib.sha256(call(owner, "GET", persisted["download"])).hexdigest()
            == persisted["sha256"]
        )
