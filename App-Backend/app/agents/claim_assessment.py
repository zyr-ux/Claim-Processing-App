from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.core.config import get_settings
from app.db.models import Evidence
from app.prompts.claim_prompts import (
    ASSESSMENT_SUMMARY_PROMPT,
    IMAGE_OBSERVATION_PROMPT,
    PROMPT_VERSION,
)
from app.retrieval.query_rewriter import rewrite_policy_query
from app.retrieval.retriever import retrieve_policy_context
from app.schemas.ai_outputs import AssessmentNarrativeWithCitationIds, DamageAnalysis
from app.schemas.assessment import AssessmentInput
from app.services.llm_gateway import generate_structured


def analyze_claim_photo(db: Session, claim_id: str, evidence_id: str) -> dict:
    evidence = db.scalar(
        select(Evidence).where(
            Evidence.id == evidence_id,
            Evidence.claim_id == claim_id,
        )
    )
    if evidence is None or evidence.content_type not in {"image/jpeg", "image/png"}:
        raise ValueError("image_evidence_unavailable")

    object_key = evidence.object_key
    content_type = evidence.content_type
    db.rollback()
    settings = get_settings()
    root = settings.upload_dir.resolve()
    path = (root / object_key).resolve()
    if path.parent != root or not path.is_file():
        raise ValueError("image_evidence_unavailable")

    image_bytes = path.read_bytes()
    if len(image_bytes) > 12 * 1024 * 1024:
        raise ValueError("image_evidence_unavailable")

    analysis = generate_structured(
        f"{IMAGE_OBSERVATION_PROMPT}\nPrompt version: {PROMPT_VERSION}\nUse image_id: {evidence_id}",
        DamageAnalysis,
        image=(image_bytes, content_type),
    )
    if any(
        item.image_id != evidence_id or item.hidden_damage_assessed
        for item in analysis.observations
    ):
        raise ValueError("provider_output_invalid")
    return {
        "prompt_version": PROMPT_VERSION,
        "observations": analysis.model_dump(mode="json"),
    }


def prepare_claim_assessment(
    db: Session,
    actor: Actor,
    claim_id: str,
    assessment_input: AssessmentInput,
) -> dict:
    query = "assessment support for " + ", ".join(
        item.item_code for item in assessment_input.repair_items
    )
    rewritten = rewrite_policy_query(query, {})
    citations = [
        item["citation"]
        for item in retrieve_policy_context(
            db,
            actor,
            claim_id=claim_id,
            question=rewritten,
            top_k=20,
            top_n=5,
        )
    ]
    citations_by_id = {
        f"C{index}": citation for index, citation in enumerate(citations, 1)
    }
    excerpts_by_id = {
        citation_id: citation["excerpt"]
        for citation_id, citation in citations_by_id.items()
    }
    safe_input = {
        "verified_fact_names": sorted(
            {item.fact for item in assessment_input.verified_facts}
        ),
        "repair_items": [
            {"item_code": item.item_code, "quantity": item.quantity}
            for item in assessment_input.repair_items
        ],
        "prior_payment_history_provided": (
            assessment_input.previous_paid_own_damage is not None
        ),
    }
    prompt = (
        f"{ASSESSMENT_SUMMARY_PROMPT}\nPrompt version: {PROMPT_VERSION}\n"
        f"Assessment input summary: {safe_input}\n"
        f"Policy excerpts by citation ID: {excerpts_by_id}\n"
        "Provide an untrusted narrative proposal only. Do not infer missing facts or make a decision. "
        "Return only supplied citation IDs in citation_ids. Use an empty list if no excerpt supports the summary."
    )
    proposal = generate_structured(prompt, AssessmentNarrativeWithCitationIds)
    if any(citation_id not in citations_by_id for citation_id in proposal.citation_ids):
        raise ValueError("citation_validation_failed")

    narrative = proposal.model_dump(mode="json", exclude={"citation_ids"})
    narrative["citations"] = [
        citations_by_id[citation_id]
        for citation_id in dict.fromkeys(proposal.citation_ids)
    ]
    return {"proposal": narrative, "citations": citations}
