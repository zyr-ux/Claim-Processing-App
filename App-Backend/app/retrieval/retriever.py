from collections.abc import Sequence
from io import BytesIO
import hashlib
from typing import Any

from fastapi import HTTPException
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.db.models import PolicySource
from app.repositories.claims import (
    get_scoped_claim,
    get_scoped_policy,
    search_policy_chunks,
)
from app.retrieval.embeddings import embed_texts
from app.retrieval.reranker import rerank


def retrieve_policy_context(
    db: Session,
    actor: Actor,
    *,
    claim_id: str,
    question: str,
    top_k: int = 20,
    top_n: int = 5,
) -> list[dict]:
    if not 1 <= top_k <= 100 or not 1 <= top_n <= min(top_k, 20):
        raise ValueError("Retrieval limits are outside the supported range")
    if not question.strip() or len(question) > 2000:
        raise ValueError("Question must contain 1 to 2000 characters")
    claim = get_scoped_claim(db, actor, claim_id)
    if claim.policy_id is None:
        raise HTTPException(status_code=409, detail="Claim has no verified policy schedule")
    policy = get_scoped_policy(db, actor, claim.policy_id)
    policy_id, version = policy.id, policy.version
    db.rollback()
    query_embedding = embed_texts([question])[0]
    chunks = search_policy_chunks(
        db,
        actor,
        claim_id=claim_id,
        policy_id=policy_id,
        version=version,
        embedding=query_embedding,
        limit=top_k,
    )
    source_ids = {chunk.source_id for chunk in chunks}
    sources = (
        {
            source.id: source
            for source in db.scalars(
                select(PolicySource).where(PolicySource.id.in_(source_ids))
            )
        }
        if source_ids
        else {}
    )
    candidates = []
    parsed_pages: dict[str, Sequence[Any]] = {}
    for chunk in chunks:
        source = sources.get(chunk.source_id)
        if source is None or source.pdf_bytes is None:
            continue
        if hashlib.sha256(source.pdf_bytes).hexdigest() != source.rendered_sha256:
            continue
        pages = parsed_pages.get(chunk.source_id)
        if pages is None:
            pages = PdfReader(BytesIO(source.pdf_bytes)).pages
            parsed_pages[chunk.source_id] = pages
        if not 1 <= chunk.page_number <= len(pages):
            continue
        actual_page = pages[chunk.page_number - 1].extract_text() or ""
        if chunk.section not in actual_page or chunk.content.strip() not in actual_page:
            continue
        candidates.append(
            {
                "chunk_id": chunk.chunk_id,
                "content": chunk.content,
                "citation": {
                    "policy_id": policy_id,
                    "version": chunk.version,
                    "source_sha256": source.sha256,
                    "section": chunk.section,
                    "page_number": chunk.page_number,
                    "excerpt": chunk.content,
                },
            }
        )
    db.rollback()
    return rerank(question, candidates, top_n=top_n)


class PolicyContextRetriever(BaseRetriever):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    db: Session
    actor: Actor
    claim_id: str
    top_k: int = 20
    top_n: int = 5

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
    ) -> list[Document]:
        chunks = retrieve_policy_context(
            self.db,
            self.actor,
            claim_id=self.claim_id,
            question=query,
            top_k=self.top_k,
            top_n=self.top_n,
        )
        return [
            Document(
                page_content=item["content"],
                metadata={
                    "chunk_id": item["chunk_id"],
                    "citation": item["citation"],
                },
            )
            for item in chunks
        ]
