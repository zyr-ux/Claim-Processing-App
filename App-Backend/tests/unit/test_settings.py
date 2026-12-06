from app.core.config import Settings


def test_settings_allow_provider_key_to_be_added_later():
    settings = Settings(_env_file=None, session_secret="s" * 32)
    assert settings.google_api_key is None
    assert settings.ai_max_attempts == 3
    assert settings.ai_max_output_tokens == 2048
