from typing import Any, TypedDict


class ClaimAssistantState(TypedDict, total=False):
    question: str
    context: dict[str, Any]
    rewritten_query: str
    retrieved_chunks: list[dict[str, Any]]
    citations: list[dict[str, Any]]
    tool_observations: list[dict[str, Any]]
    prompt_text: str
