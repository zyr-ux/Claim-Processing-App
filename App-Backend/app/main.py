from contextlib import asynccontextmanager
from uuid import uuid4
import asyncio
from contextlib import suppress
from app.services.reference_jobs import recover_reference_jobs
from app.services.ai_jobs import recover_ai_jobs
from app.memory.long_term import purge_expired_memory
from app.memory.short_term import purge_expired_chat_turns

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.auth import router as auth_router
from app.api.routes.admin import router as admin_router
from app.api.routes.chat import router as chat_router
from app.api.routes.claims import router as claims_router
from app.api.routes.evidence import router as evidence_router
from app.api.routes.health import router as health_router
from app.api.routes.review import router as review_router
from app.api.routes.tools import router as tools_router
from app.api.routes.memory import router as memory_router
from app.core.config import Settings, get_settings
from app.db.session import create_session_factory
from app.schemas.common import ErrorEnvelope


def error_response(
    request: Request, code: str, message: str, status_code: int, fields=None
):
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "field_errors": fields or {},
                "request_id": getattr(request.state, "request_id", "unknown"),
            }
        },
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()
    app_engine, session_factory = create_session_factory(app_settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async def worker():
            while True:
                try:
                    await asyncio.to_thread(recover_reference_jobs, session_factory)
                    await asyncio.to_thread(recover_ai_jobs, session_factory)
                    await asyncio.to_thread(_purge_expired_context, session_factory)
                except Exception:
                    pass
                await asyncio.sleep(15)
        task = asyncio.create_task(worker())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            app_engine.dispose()

    app = FastAPI(
        title="Motor Claim Processing Assistant",
        version="1.0.0",
        lifespan=lifespan,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        responses={
            401: {"model": ErrorEnvelope, "description": "Authentication required"},
            403: {"model": ErrorEnvelope, "description": "Operation forbidden"},
            404: {"model": ErrorEnvelope, "description": "Object not found"},
            409: {
                "model": ErrorEnvelope,
                "description": "Revision or idempotency conflict",
            },
            422: {"model": ErrorEnvelope, "description": "Request validation failed"},
            429: {"model": ErrorEnvelope, "description": "Request throttled"},
            500: {"model": ErrorEnvelope, "description": "Unexpected server error"},
        },
    )
    app.state.engine = app_engine
    app.state.session_factory = session_factory
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=app_settings.allowed_hosts)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key"],
    )

    @app.middleware("http")
    async def attach_request_id(request: Request, call_next):
        request.state.request_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        code = {
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            409: "conflict",
            413: "file_too_large",
            422: "invalid_request",
            429: "rate_limited",
        }.get(exc.status_code, "request_failed")
        message = (
            exc.detail
            if isinstance(exc.detail, str)
            else "Request could not be completed"
        )
        return error_response(request, code, message, exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        field_errors: dict[str, list[str]] = {}
        for error in exc.errors():
            field = ".".join(
                str(part)
                for part in error["loc"]
                if part not in {"body", "query", "path", "header"}
            )
            field_errors.setdefault(field or "request", []).append(error["msg"])
        return error_response(
            request, "invalid_request", "Request validation failed", 422, field_errors
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, _: Exception):
        return error_response(
            request, "internal_error", "An unexpected error occurred", 500
        )

    app.include_router(health_router, prefix="/api/v1")
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(claims_router, prefix="/api/v1")
    app.include_router(chat_router, prefix="/api/v1")
    app.include_router(review_router, prefix="/api/v1")
    app.include_router(evidence_router, prefix="/api/v1")
    app.include_router(admin_router, prefix="/api/v1")
    app.include_router(tools_router, prefix="/api/v1")
    app.include_router(memory_router, prefix="/api/v1")
    return app


def _purge_expired_context(session_factory):
    with session_factory() as db:
        purge_expired_memory(db)
    with session_factory() as db:
        purge_expired_chat_turns(db)


app = create_app()
