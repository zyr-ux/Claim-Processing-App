import base64
import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from app.api.dependencies import Actor
from app.core.config import get_settings
from app.schemas.review import ReviewDecisionInput
from app.services.idempotency import reserve_idempotency
from app.tools import claim_tools
from app.tools.registry import TOOL_REGISTRY


def issue_tool_confirmation(
    actor: Actor,
    tool_name: str,
    arguments: dict[str, Any],
    idempotency_key: str,
    *,
    lifetime_seconds: int = 300,
) -> str:
    spec = TOOL_REGISTRY.get(tool_name)
    if spec is None or not spec.writes:
        raise ValueError("Confirmation applies only to registered write tools")
    try:
        arguments = spec.input_model.model_validate(arguments).model_dump(mode="json")
    except Exception as exc:
        raise ValueError("Tool arguments do not match the registered schema") from exc
    payload = {
        "actor_id": actor.id,
        "tool_name": tool_name,
        "arguments_hash": _arguments_hash(arguments),
        "idempotency_key": idempotency_key,
        "expires_at": int(time.time()) + min(max(lifetime_seconds, 1), 600),
    }
    encoded = _encode(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    signature = _sign(encoded)
    return f"{encoded}.{signature}"


def execute_tool(
    db: Session,
    actor: Actor,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    channel: str,
    confirmation_token: str | None = None,
    idempotency_key: str | None = None,
) -> Any:
    spec = TOOL_REGISTRY.get(tool_name)
    if spec is None:
        raise HTTPException(status_code=404, detail="Tool is not available")
    if actor.role not in spec.roles:
        raise HTTPException(status_code=403, detail="Tool is not allowed for this actor")
    if channel == "agent" and not spec.model_callable:
        raise HTTPException(status_code=403, detail="Tool is reserved for human operators")
    if channel not in {"agent", "human"}:
        raise HTTPException(status_code=400, detail="Invalid tool execution channel")
    try:
        payload = spec.input_model.model_validate(arguments)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Tool arguments do not match its schema") from exc
    normalized = payload.model_dump(mode="json")
    if spec.writes:
        if not idempotency_key or not confirmation_token:
            raise HTTPException(status_code=403, detail="Write tools require a bound confirmation and idempotency key")
        _verify_confirmation(
            confirmation_token,
            actor,
            tool_name,
            normalized,
            idempotency_key,
        )
        scope_id = normalized.get("claim_id", actor.insurer_id or "global")
        replay = reserve_idempotency(
            db,
            actor,
            f"tool.{tool_name}",
            scope_id,
            idempotency_key,
            normalized,
        )
        if replay.response_body is not None:
            return replay.response_body

    result = _dispatch(
        db,
        actor,
        tool_name,
        payload,
        idempotency_key=idempotency_key,
    )
    encoded_result = jsonable_encoder(result)
    if spec.writes:
        replay.response_body = encoded_result
        db.commit()
    return encoded_result


def _dispatch(
    db: Session,
    actor: Actor,
    name: str,
    payload,
    *,
    idempotency_key: str | None,
):
    if name == "get_claim":
        return claim_tools.get_claim(db, actor, payload.claim_id)
    if name == "list_claim_evidence":
        return claim_tools.list_claim_evidence(db, actor, payload.claim_id)
    if name == "validate_claim_completeness":
        return claim_tools.validate_claim_completeness(db, actor, payload.claim_id)
    if name == "search_policy_clauses":
        return claim_tools.search_policy_clauses(db, actor, payload.claim_id, payload.question)
    if name == "check_policy_coverage":
        return claim_tools.check_policy_coverage(db, actor, payload.claim_id)
    if name == "calculate_deductible":
        return claim_tools.calculate_deductible(db, actor, payload.claim_id)
    if name == "calculate_repair_estimate":
        return claim_tools.calculate_repair_estimate(db, actor, payload.claim_id)
    if name == "request_additional_evidence":
        return claim_tools.request_additional_evidence(
            db,
            actor,
            payload.claim_id,
            expected_revision=payload.expected_revision,
            checklist=payload.checklist,
            due_at=payload.due_at,
            reason=payload.reason,
        )
    if name == "update_claim_status":
        return claim_tools.update_claim_status(
            db,
            actor,
            payload.claim_id,
            target_status=payload.target_status,
            expected_revision=payload.expected_revision,
            checklist=payload.checklist,
            due_at=payload.due_at,
            reason=payload.reason,
        )
    if name == "assign_claim":
        return claim_tools.assign_claim(
            db,
            actor,
            payload.claim_id,
            expected_revision=payload.expected_revision,
            adjuster_id=payload.adjuster_id,
            reason=payload.reason,
        )
    if name == "create_review_decision":
        if idempotency_key is None:
            raise HTTPException(status_code=403, detail="Review decisions require an idempotency key")
        review_payload = ReviewDecisionInput(**payload.model_dump(exclude={"claim_id"}))
        return claim_tools.create_review_decision(
            db,
            actor,
            payload.claim_id,
            idempotency_key=idempotency_key,
            payload=review_payload,
        )
    if name == "add_claim_note":
        return claim_tools.add_claim_note(
            db,
            actor,
            payload.claim_id,
            content=payload.content,
            audience=payload.audience,
        )
    raise HTTPException(status_code=404, detail="Tool is not available")


def _verify_confirmation(token, actor, name, arguments, key) -> None:
    try:
        encoded, signature = token.split(".", 1)
        expected_signature = _sign(encoded)
        if not hmac.compare_digest(signature, expected_signature):
            raise ValueError
        payload = json.loads(_decode(encoded))
        valid = (
            payload["actor_id"] == actor.id
            and payload["tool_name"] == name
            and payload["arguments_hash"] == _arguments_hash(arguments)
            and payload["idempotency_key"] == key
            and payload["expires_at"] >= int(time.time())
        )
        if not valid:
            raise ValueError
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=403, detail="Confirmation is invalid or expired") from exc


def _arguments_hash(arguments: dict[str, Any]) -> str:
    canonical = json.dumps(arguments, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _sign(encoded: str) -> str:
    secret = get_settings().session_secret.get_secret_value().encode()
    signature = hmac.new(secret, encoded.encode(), hashlib.sha256).digest()
    return _encode(signature)


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
