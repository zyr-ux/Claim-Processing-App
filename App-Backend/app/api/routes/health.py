from fastapi import APIRouter, Request, Response
from sqlalchemy import text

router = APIRouter(tags=["operations"])
EXPECTED_MIGRATION = "0001_m0_m1_initial"


@router.get("/health")
def liveness():
    return {"status": "ok"}


@router.get("/ready")
def readiness(request: Request, response: Response):
    checks = {
        "database": "unavailable",
        "migration": "unavailable",
        "vector_extension": "unavailable",
    }
    try:
        with request.app.state.engine.connect() as connection:
            checks["database"] = "ok"
            migration = connection.scalar(
                text("SELECT version_num FROM alembic_version LIMIT 1")
            )
            checks["migration"] = (
                "ok" if migration == EXPECTED_MIGRATION else "not_current"
            )
            vector_version = connection.scalar(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
            checks["vector_extension"] = (
                "ok"
                if vector_version and vector_version.startswith("0.8.")
                else "not_configured"
            )
    except Exception:
        pass
    ready = all(value == "ok" for value in checks.values())
    if not ready:
        response.status_code = 503
    return {"status": "ready" if ready else "not_ready", "checks": checks}
