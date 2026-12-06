from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.prompts.claim_prompts import ASSESSMENT_SUMMARY_PROMPT, PROMPT_VERSION
from app.retrieval.query_rewriter import rewrite_policy_query
from app.retrieval.retriever import retrieve_policy_context
from app.schemas.ai_outputs import AssessmentNarrative
from app.services.llm_gateway import generate_structured


def handle_claim_question(
    question: str,
    claim_id: str,
    actor: Actor,
    context: dict,
    db: Session,
) -> dict:
    rewritten = rewrite_policy_query(question, context)
    retrieved = retrieve_policy_context(
        db, actor, claim_id=claim_id, question=rewritten, top_k=20, top_n=5
    )
    citations = [item["citation"] for item in retrieved]
    prompt = (
        f"{ASSESSMENT_SUMMARY_PROMPT}\nPrompt version: {PROMPT_VERSION}\n"
        f"Claim-scoped user question: {question}\n"
        f"Verified claim context: {context}\n"
        f"Recent claim-scoped conversation for continuity only: {context.get('recent_conversation', [])}\n"
        f"Retrieved policy excerpts and exact citation metadata: {citations}\n"
        "Cite only supplied metadata exactly; return no citations if none support the answer."
    )
    narrative = generate_structured(prompt, AssessmentNarrative)
    if any(citation.model_dump() not in citations for citation in narrative.citations):
        raise ValueError("citation_validation_failed")
    return {
        "prompt_version": PROMPT_VERSION,
        "proposal": narrative.model_dump(mode="json"),
        "citations": citations,
    }
