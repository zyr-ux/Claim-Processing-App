from functools import lru_cache
from pathlib import Path

from alembic.script import ScriptDirectory
from fastapi import APIRouter, Request, Response
from sqlalchemy import text

router = APIRouter(tags=["operations"])


@lru_cache
def migration_heads() -> frozenset[str]:
    return frozenset(
        ScriptDirectory(str(Path(__file__).resolve().parents[3] / "migrations")).get_heads()
    )


@router.get("/health")
def liveness():
    return {"status": "ok"}


@router.get("/ready")
def readiness(request: Request, response: Response):
    checks = {
        "database": "unavailable",
        "migration": "unavailable",
        "vector_extension": "unavailable",
        "vector_schema": "unavailable",
    }
    try:
        with request.app.state.engine.connect() as connection:
            checks["database"] = "ok"
            has_version_table = connection.scalar(text("SELECT to_regclass('alembic_version')"))
            migrations = (
                set(connection.scalars(text("SELECT version_num FROM alembic_version")))
                if has_version_table else set()
            )
            checks["migration"] = (
                "ok" if migrations == migration_heads() else "not_current"
            )
            vector_version = connection.scalar(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
            checks["vector_extension"] = (
                "ok"
                if vector_version and vector_version.startswith("0.8.")
                else "not_configured"
            )
            vector_type = connection.scalar(text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = to_regclass('policy_chunks') "
                "AND attname = 'embedding' AND NOT attisdropped"
            ))
            checks["vector_schema"] = "ok" if vector_type == "vector(384)" else "not_configured"
    except Exception:
        pass
    ready = all(value == "ok" for value in checks.values())
    if not ready:
        response.status_code = 503
    return {"status": "ready" if ready else "not_ready", "checks": checks}
