from functools import partial
from typing import Any

from langchain_core.tools import StructuredTool
from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.services.tool_executor import execute_tool
from app.tools.registry import TOOL_REGISTRY


def _invoke_registered_tool(
    db: Session,
    actor: Actor,
    tool_name: str,
    **arguments: Any,
) -> Any:
    return execute_tool(db, actor, tool_name, arguments, channel="agent")


def build_langchain_tools(db: Session, actor: Actor) -> list[StructuredTool]:
    return [
        StructuredTool.from_function(
            func=partial(_invoke_registered_tool, db, actor, spec.name),
            name=spec.name,
            description=spec.description,
            args_schema=spec.input_model,
        )
        for spec in TOOL_REGISTRY.values()
        if not spec.writes and spec.model_callable and actor.role in spec.roles
    ]

