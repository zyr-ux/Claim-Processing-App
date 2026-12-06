import pytest

from app.core.config import Settings
from app.schemas.ai_outputs import AssessmentNarrative
from app.services.ai_jobs import _safe_job_error
from app.services.llm_gateway import redact_prompt_text


def test_provider_fails_closed_when_api_key_is_not_configured():
    from app.services.llm_gateway import generate_structured

    settings = Settings(_env_file=None, session_secret="s" * 32, google_api_key=None)
    with pytest.raises(RuntimeError, match="provider_unconfigured"):
        generate_structured("question", AssessmentNarrative, settings)


def test_gemini_structured_output_configuration_accepts_project_schema():
    from google.genai import types

    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=AssessmentNarrative,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        max_output_tokens=2048,
    )
    assert config.response_schema is AssessmentNarrative


def test_prompt_redacts_common_direct_identifiers():
    assert redact_prompt_text("Email: claim@example.test") == "Email=[REDACTED]"
    assert "claim@example.test" not in redact_prompt_text("Contact claim@example.test")
    assert "9876543210" not in redact_prompt_text("phone=9876543210")
    assert "Alice" not in redact_prompt_text('{"named_insured":"Alice"}')


def test_job_errors_do_not_expose_provider_response_text():
    assert (
        _safe_job_error(ValueError("private model response content"))
        == "provider_or_output_invalid"
    )
    assert _safe_job_error(ValueError("stale_job")) == "stale_job"
