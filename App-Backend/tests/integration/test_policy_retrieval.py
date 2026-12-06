import hashlib
import io
import os
from pathlib import Path

import pytest
from pypdf import PdfReader
from sqlalchemy import select

from app.api.dependencies import Actor
from app.core.config import get_settings
from app.db.models import PolicySource, User
from app.db.session import create_session_factory
from app.repositories.claims import search_policy_chunks
from app.services.ingestion import extract_canonical_policy
from .support import call, job


def test_policy_citations_and_ranking(actors, assigned_claim):
    clients, _, policy, other_policies = actors
    admin, owner = clients["admin"], clients["owner"]
    _, claim, _ = assigned_claim
    document = Path(os.environ["CLAIMS_TEST_PLAN"])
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
            pages = [
                page.extract_text()
                for page in PdfReader(io.BytesIO(source.pdf_bytes)).pages
            ]
            assert (
                source.rendered_sha256 == hashlib.sha256(source.pdf_bytes).hexdigest()
            )
            owner_email = call(owner, "GET", "sessions/current")["email"]
            user_id = db.scalar(select(User.id).where(User.email == owner_email))
            with pytest.raises(ValueError, match="384 dimensions"):
                search_policy_chunks(
                    db,
                    Actor(user_id, "claimant", policy["insurer_id"]),
                    claim_id=claim.split("/")[-1],
                    policy_id=policy["id"],
                    version="1.0",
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
        results = call(
            owner, "POST", f"{claim}/policy/search", json={"question": question}
        )
        assert results
        for hit in results:
            citation = hit["citation"]
            assert (
                citation["policy_id"] == policy["id"] and citation["version"] == "1.0"
            )
            assert citation["source_sha256"] == source_hash
            assert citation["section"] in pages[citation["page_number"] - 1]
        ranks.append(
            next(
                (
                    i
                    for i, hit in enumerate(results, 1)
                    if hit["citation"]["section"] == section
                ),
                0,
            )
        )
    assert all(ranks), f"Missing relevant sections: {ranks}"
    print(
        f"M2 Recall@5={sum(bool(rank) for rank in ranks) / len(ranks):.3f}, "
        f"MRR@5={sum(1 / rank for rank in ranks if rank) / len(ranks):.3f}"
    )
