from collections.abc import Iterable
from datetime import UTC, datetime

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ChatTurn

MAX_TURNS = 8
MAX_CONTEXT_CHARACTERS = 8_000


def build_short_term_context(messages: Iterable[dict], max_turns: int = MAX_TURNS) -> list[dict[str, str]]:
    if not 1 <= max_turns <= MAX_TURNS:
        raise ValueError("Conversation context is limited to eight turns")
    bounded: list[dict[str, str]] = []
    remaining = MAX_CONTEXT_CHARACTERS
    for message in reversed(list(messages)[-max_turns:]):
        role, content = message.get("role"), message.get("content")
        if role not in {"user", "assistant"} or not isinstance(content, str):
            continue
        content = content[-remaining:]
        if not content:
            break
        bounded.append({"role": role, "content": content})
        remaining -= len(content)
        if remaining <= 0:
            break
    return list(reversed(bounded))


def purge_expired_chat_turns(db: Session, *, now: datetime | None = None) -> int:
    expired = list(db.scalars(select(ChatTurn).where(
        ChatTurn.expires_at <= (now or datetime.now(UTC))
    ).with_for_update(skip_locked=True).limit(500)))
    for turn in expired:
        db.delete(turn)
    db.commit()
    return len(expired)


def to_langchain_messages(messages: Iterable[dict]) -> list[BaseMessage]:
    converted: list[BaseMessage] = []
    for message in build_short_term_context(messages):
        if message["role"] == "user":
            converted.append(HumanMessage(content=message["content"]))
        else:
            converted.append(AIMessage(content=message["content"]))
    return converted
