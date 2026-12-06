import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.api.routes.health import migration_heads
from app.core.config import get_settings


def test_readiness_rejects_missing_dependencies():
    empty_database = os.getenv("CLAIMS_TEST_EMPTY_DB")
    if not empty_database:
        pytest.skip("Requires a disposable, unmigrated database")
    from app.main import create_app

    settings = get_settings()
    url = make_url(settings.database_url).set(database=empty_database)
    test_settings = settings.model_copy(
        update={"database_url": url.render_as_string(hide_password=False)}
    )
    app = create_app(test_settings)
    probe = TestClient(app, base_url="http://localhost")
    try:
        response = probe.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json()["checks"]["migration"] == "not_current"
        with app.state.engine.begin() as connection:
            connection.execute(
                text("CREATE TABLE alembic_version (version_num varchar(128))")
            )
            for head in migration_heads():
                connection.execute(
                    text("INSERT INTO alembic_version VALUES (:head)"), {"head": head}
                )
        response = probe.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json()["checks"] == {
            "database": "ok",
            "migration": "ok",
            "vector_extension": "not_configured",
            "vector_schema": "not_configured",
        }
        with app.state.engine.begin() as connection:
            connection.execute(text("CREATE EXTENSION vector"))
            connection.execute(text("CREATE TABLE policy_chunks (embedding vector(3))"))
        response = probe.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json()["checks"]["vector_extension"] == "ok"
        assert response.json()["checks"]["vector_schema"] == "not_configured"
    finally:
        app.state.engine.dispose()

    unreachable_url = url.set(host="127.0.0.1", port=1)
    unavailable = create_app(
        settings.model_copy(
            update={
                "database_url": unreachable_url.render_as_string(hide_password=False)
            },
        )
    )
    try:
        probe = TestClient(unavailable, base_url="http://localhost")
        assert probe.get("/api/v1/health").status_code == 200
        response = probe.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json()["checks"]["database"] == "unavailable"
    finally:
        unavailable.state.engine.dispose()
