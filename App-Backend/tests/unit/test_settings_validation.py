import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.mark.parametrize("secret", [None, "short", "replace-with-" + "x" * 32])
def test_settings_reject_missing_or_unsafe_secret(monkeypatch, secret):
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    if secret is not None:
        monkeypatch.setenv("SESSION_SECRET", secret)
    with pytest.raises(ValidationError, match="session_secret"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://app:app@localhost/claims",
        "postgresql+pg8000://app:app@/claims",
    ],
)
def test_settings_require_valid_pg8000_url(url):
    with pytest.raises(ValidationError, match="database_url") as error:
        Settings(_env_file=None, session_secret="s" * 32, database_url=url)
    assert url not in str(error.value)
