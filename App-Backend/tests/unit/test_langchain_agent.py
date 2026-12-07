from typing import Any
from unittest.mock import MagicMock

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from sqlalchemy.orm import Session

from app.agents import claim_assistant
from app.agents.chat_model import GeminiGatewayChatModel
from app.api.dependencies import Actor
from app.core.config import Settings
from app.memory.short_term import to_langchain_messages
from app.schemas.ai_outputs import AssessmentNarrative
from app.tools.langchain_tools import build_langchain_tools


class _StubToolChatModel(BaseChatModel):
    responses: list[AIMessage]
    bound: list[Any] = []

    @property
    def _llm_type(self) -> str:
        return "stub-tool-chat"

    def bind_tools(self, tools, **kwargs):
        return self.model_copy(update={"bound": list(tools)})

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        reply = self.responses.pop(0)
        return ChatResult(generations=[ChatGeneration(message=reply)])


def test_build_langchain_tools_filters_by_role_and_read_only():
    db = MagicMock()
    claimant_tools = {t.name for t in build_langchain_tools(db, Actor("u1", "claimant", "ins1"))}
    adjuster_tools = {t.name for t in build_langchain_tools(db, Actor("u2", "adjuster", "ins1"))}

    assert claimant_tools == {"get_claim", "list_claim_evidence", "search_policy_clauses"}
    assert "validate_claim_completeness" in adjuster_tools
    assert "check_policy_coverage" in adjuster_tools
    assert "request_additional_evidence" not in adjuster_tools
    assert "update_claim_status" not in adjuster_tools


def test_to_langchain_messages_maps_roles():
    result = to_langchain_messages(
        [
            {"role": "user", "content": "Is theft covered?"},
            {"role": "assistant", "content": "Yes, subject to policy terms."},
        ]
    )
    assert isinstance(result[0], HumanMessage)
    assert isinstance(result[1], AIMessage)
    assert result[0].content == "Is theft covered?"


def test_gemini_gateway_chat_model_fails_closed_without_key():
    settings = Settings(_env_file=None, session_secret="s" * 32, google_api_key=None)
    model = GeminiGatewayChatModel(settings=settings)
    with pytest.raises(RuntimeError, match="provider_unconfigured"):
        model.invoke([HumanMessage(content="hello")])


def test_claim_assistant_chain_executes_tool_calls(monkeypatch):
    citation = {
        "policy_id": "pol-1",
        "version": "1.0",
        "source_sha256": "abc",
        "section": "Cover",
        "page_number": 1,
        "excerpt": "Collision is covered.",
    }
    monkeypatch.setattr(
        "app.retrieval.retriever.retrieve_policy_context",
        lambda db, actor, *, claim_id, question, top_k=20, top_n=5: [
            {"chunk_id": "c1", "content": "Collision is covered.", "citation": citation}
        ],
    )
    monkeypatch.setattr(
        "app.tools.langchain_tools.execute_tool",
        lambda db, actor, tool_name, arguments, *, channel: {
            "id": arguments["claim_id"],
            "status": "under_assessment",
        },
    )

    captured_prompts: list[str] = []

    def fake_generate_structured(prompt: str, schema):
        captured_prompts.append(prompt)
        return AssessmentNarrative(
            plain_language_summary="Collision is covered.",
            facts_used=["Status is under_assessment"],
            unresolved_questions=[],
            next_action="no_action",
            citations=[citation],
        )

    monkeypatch.setattr(claim_assistant, "generate_structured", fake_generate_structured)

    stub_model = _StubToolChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call-1",
                        "name": "get_claim",
                        "args": {"claim_id": "claim-1"},
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="Ready to summarize."),
        ]
    )

    chain = claim_assistant.build_claim_assistant_chain(
        MagicMock(spec=Session),
        Actor("u1", "claimant", "ins1"),
        "claim-1",
        chat_model=stub_model,
    )
    result = chain.invoke({"question": "Is my car covered?", "context": {}})

    assert result["proposal"]["plain_language_summary"] == "Collision is covered."
    assert result["citations"] == [citation]
    assert "under_assessment" in captured_prompts[0]
