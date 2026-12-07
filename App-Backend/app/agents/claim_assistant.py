from collections.abc import Sequence
from functools import partial
import json
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import BaseTool
from sqlalchemy.orm import Session

from app.agents.chat_model import GeminiGatewayChatModel
from app.agents.state import ClaimAssistantState
from app.api.dependencies import Actor
from app.memory.short_term import to_langchain_messages
from app.prompts.claim_prompts import (
    ASSESSMENT_SUMMARY_PROMPT,
    CLAIM_ASSISTANT_PROMPT,
    PROMPT_VERSION,
)
from app.retrieval.query_rewriter import rewrite_policy_query
from app.retrieval.retriever import PolicyContextRetriever
from app.schemas.ai_outputs import AssessmentNarrative
from app.services.llm_gateway import generate_structured
from app.tools.langchain_tools import build_langchain_tools

MAX_AGENT_TOOL_STEPS = 4


def _rewrite_step(state: ClaimAssistantState) -> ClaimAssistantState:
    rewritten = rewrite_policy_query(state["question"], state["context"])
    return {**state, "rewritten_query": rewritten}


def _retrieve_step(
    state: ClaimAssistantState,
    *,
    retriever: PolicyContextRetriever,
) -> ClaimAssistantState:
    docs = retriever.invoke(state["rewritten_query"])
    citations = [doc.metadata["citation"] for doc in docs]
    return {
        **state,
        "retrieved_chunks": [
            {
                "chunk_id": doc.metadata["chunk_id"],
                "content": doc.page_content,
                "citation": doc.metadata["citation"],
            }
            for doc in docs
        ],
        "citations": citations,
    }


def _tool_agent_step(
    state: ClaimAssistantState,
    *,
    tools: Sequence[BaseTool],
    chat_model: BaseChatModel,
) -> ClaimAssistantState:
    if not tools:
        return {**state, "tool_observations": []}
    tools_by_name = {tool.name: tool for tool in tools}
    bound_model = chat_model.bind_tools(tools)
    context = state["context"]
    messages = [
        SystemMessage(content=ASSESSMENT_SUMMARY_PROMPT),
        *to_langchain_messages(context.get("recent_conversation", [])),
        HumanMessage(
            content=(
                f"Question: {state['question']}\n"
                f"Verified claim context: {context}\n"
                f"Retrieved citations: {state['citations']}\n"
                "Call read-only claim tools only if additional verified facts are needed."
            )
        ),
    ]
    observations: list[dict[str, Any]] = []
    for _ in range(MAX_AGENT_TOOL_STEPS):
        response = bound_model.invoke(messages)
        messages.append(response)
        if not getattr(response, "tool_calls", None):
            break
        for call in response.tool_calls:
            tool = tools_by_name.get(call["name"])
            if tool is None:
                output: Any = {"error": f"Unknown tool: {call['name']}"}
            else:
                output = tool.invoke(call.get("args", {}))
            observations.append(
                {"tool": call["name"], "args": call.get("args", {}), "output": output}
            )
            messages.append(
                ToolMessage(
                    content=json.dumps(output, default=str),
                    tool_call_id=call["id"],
                    name=call["name"],
                )
            )
    return {**state, "tool_observations": observations}


def _format_prompt_step(state: ClaimAssistantState) -> ClaimAssistantState:
    context = state["context"]
    enriched_context = (
        {**context, "tool_observations": state.get("tool_observations", [])}
        if state.get("tool_observations")
        else context
    )
    prompt_text = CLAIM_ASSISTANT_PROMPT.format(
        system_prompt=ASSESSMENT_SUMMARY_PROMPT,
        prompt_version=PROMPT_VERSION,
        question=state["question"],
        context=enriched_context,
        recent_conversation=context.get("recent_conversation", []),
        citations=state["citations"],
    )
    return {**state, "prompt_text": prompt_text}


def _generate_step(state: ClaimAssistantState) -> dict[str, Any]:
    narrative = generate_structured(state["prompt_text"], AssessmentNarrative)
    citations = state["citations"]
    if any(citation.model_dump() not in citations for citation in narrative.citations):
        raise ValueError("citation_validation_failed")
    return {
        "prompt_version": PROMPT_VERSION,
        "proposal": narrative.model_dump(mode="json"),
        "citations": citations,
    }


def build_claim_assistant_chain(
    db: Session,
    actor: Actor,
    claim_id: str,
    *,
    chat_model: BaseChatModel | None = None,
):
    retriever = PolicyContextRetriever(db=db, actor=actor, claim_id=claim_id)
    tools = build_langchain_tools(db, actor)
    model = chat_model or GeminiGatewayChatModel()
    return (
        RunnableLambda(_rewrite_step)
        | RunnableLambda(partial(_retrieve_step, retriever=retriever))
        | RunnableLambda(partial(_tool_agent_step, tools=tools, chat_model=model))
        | RunnableLambda(_format_prompt_step)
        | RunnableLambda(_generate_step)
    )


def handle_claim_question(
    question: str,
    claim_id: str,
    actor: Actor,
    context: dict,
    db: Session,
) -> dict:
    chain = build_claim_assistant_chain(db, actor, claim_id)
    return chain.invoke({"question": question, "context": context})
