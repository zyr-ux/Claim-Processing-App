import json
import re
from typing import TypeVar

from pydantic import BaseModel

from app.core.config import Settings, get_settings

T = TypeVar("T", bound=BaseModel)
_SENSITIVE = re.compile(
    r"(?i)(email|phone|license|registration|policy_number|address|driver_name|named_insured)"
    r"[\"']?\s*[:=]\s*[\"']?[^,;\"'\n]+"
)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_PHONE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[ -]?)?(?:\(?\d{3}\)?[ -]?)?\d{3}[ -]?\d{4}(?!\w)")


def redact_prompt_text(value: str) -> str:
    redacted = _SENSITIVE.sub(lambda match: f"{match.group(1)}=[REDACTED]", value)
    redacted = _EMAIL.sub("[REDACTED_EMAIL]", redacted)
    return _PHONE.sub("[REDACTED_PHONE]", redacted)[:12000]


def _provider_schema(value):
    if isinstance(value, dict):
        return {
            key: _provider_schema(item)
            for key, item in value.items()
            if key not in {"minLength", "maxLength", "minItems", "maxItems"}
        }
    if isinstance(value, list):
        return [_provider_schema(item) for item in value]
    return value


def generate_structured(
    prompt: str,
    schema: type[T],
    settings: Settings | None = None,
    image: tuple[bytes, str] | None = None,
) -> T:
    config = settings or get_settings()
    if config.google_api_key is None:
        raise RuntimeError("provider_unconfigured")

    from google import genai
    from google.genai import types

    client = genai.Client(
        api_key=config.google_api_key.get_secret_value(),
        http_options=types.HttpOptions(timeout=config.ai_timeout_seconds * 1000),
    )
    contents: str | types.Content = redact_prompt_text(prompt)
    if image is not None:
        contents = types.Content(
            role="user",
            parts=[
                types.Part.from_text(text=contents),
                types.Part.from_bytes(data=image[0], mime_type=image[1]),
            ],
        )
    try:
        response = client.models.generate_content(
            model=config.ai_model,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=_provider_schema(schema.model_json_schema()),
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    disable=True
                ),
                temperature=0,
                max_output_tokens=config.ai_max_output_tokens,
            ),
        )
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        transient_names = {"APITimeoutError", "ConnectError", "ServerError", "ResourceExhausted"}
        if status == 429 or (isinstance(status, int) and status >= 500) or type(exc).__name__ in transient_names:
            raise TimeoutError("provider_temporarily_unavailable") from exc
        raise RuntimeError("provider_request_failed") from exc
    if not response.text:
        raise ValueError("provider_empty_response")
    return schema.model_validate(json.loads(response.text))
