from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.dependencies import Actor, require_csrf
from app.db.session import get_db
from app.repositories.claims import get_scoped_claim
from app.services.tool_executor import execute_tool, issue_tool_confirmation
from app.tools.registry import TOOL_REGISTRY


router = APIRouter(prefix="/tools", tags=["tools"])


class ToolRequest(BaseModel):
    arguments: dict
    idempotency_key: str = Field(min_length=8, max_length=128)
    confirmation_token: str | None = None


@router.post("/{name}/confirm")
def confirm_tool(name: str, payload: ToolRequest,
                 actor: Actor = Depends(require_csrf), db: Session = Depends(get_db)):
    spec = TOOL_REGISTRY.get(name)
    if spec is None or actor.role not in spec.roles or not spec.writes:
        raise HTTPException(status_code=403, detail="Tool confirmation is not permitted")
    try:
        arguments = spec.input_model.model_validate(payload.arguments).model_dump(mode="json")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid tool arguments") from exc
    get_scoped_claim(db, actor, arguments["claim_id"])
    return {"confirmation_token": issue_tool_confirmation(
        actor, name, arguments, payload.idempotency_key
    ), "arguments": arguments}


@router.post("/{name}/execute")
def run_tool(name: str, payload: ToolRequest,
             actor: Actor = Depends(require_csrf), db: Session = Depends(get_db)):
    return execute_tool(db, actor, name, payload.arguments, channel="human",
                        confirmation_token=payload.confirmation_token,
                        idempotency_key=payload.idempotency_key)
