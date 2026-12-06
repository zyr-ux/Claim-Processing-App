import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor, get_actor, require_csrf
from app.core.config import get_settings
from app.core.email import normalize_email
from app.core.security import csrf_token_for_session, secret_digest
from app.db.models import LoginThrottle, ServerSession, User
from app.db.session import get_db

router = APIRouter(prefix="/sessions", tags=["sessions"])
password_hasher = PasswordHasher()
DUMMY_HASH = password_hasher.hash(secrets.token_urlsafe(32))


class SignInInput(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=1024)

    @field_validator("email")
    @classmethod
    def validate_address(cls, value: str) -> str:
        return normalize_email(value)


class SessionRead(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    csrf_token: str


@router.post("", response_model=SessionRead)
def sign_in(
    payload: SignInInput,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    now = datetime.now(UTC)
    principal = secret_digest(
        f"{payload.email}|{request.client.host if request.client else ''}"
    )
    throttle = db.get(LoginThrottle, principal)
    if throttle and throttle.blocked_until and throttle.blocked_until > now:
        raise HTTPException(status_code=429, detail="Too many sign-in attempts")
    user = db.scalar(select(User).where(User.email == payload.email))
    password_hash = user.password_hash if user else DUMMY_HASH
    try:
        password_hasher.verify(password_hash, payload.password)
        valid = user is not None and user.active
    except VerifyMismatchError:
        valid = False
    if not valid:
        if throttle is None:
            throttle = LoginThrottle(
                principal_hash=principal, failures=0, window_started_at=now
            )
            db.add(throttle)
        if now - throttle.window_started_at > timedelta(minutes=15):
            throttle.failures = 0
            throttle.window_started_at = now
        throttle.failures += 1
        if throttle.failures >= 5:
            throttle.blocked_until = now + timedelta(minutes=15)
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    if throttle:
        db.delete(throttle)
    raw_token = secrets.token_urlsafe(32)
    csrf_token = ""
    session = ServerSession(
        user_id=user.id,
        token_hash=secret_digest(raw_token),
        csrf_hash=b"",
        expires_at=now + timedelta(hours=get_settings().session_ttl_hours),
    )
    db.add(session)
    db.flush()
    csrf_token = csrf_token_for_session(session.id)
    session.csrf_hash = secret_digest(csrf_token)
    db.commit()
    settings = get_settings()
    response.set_cookie(
        "claim_session",
        raw_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )
    return SessionRead(
        id=session.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        csrf_token=csrf_token,
    )


@router.get("/current", response_model=SessionRead)
def current_session(
    request: Request, actor: Actor = Depends(get_actor), db: Session = Depends(get_db)
):
    session = db.get(ServerSession, request.state.session_id)
    user = db.get(User, actor.id)
    if session is None or user is None:
        raise HTTPException(status_code=401, detail="Session is invalid or expired")
    csrf_token = csrf_token_for_session(session.id)
    return SessionRead(
        id=session.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        csrf_token=csrf_token,
    )


@router.delete("/current", status_code=status.HTTP_204_NO_CONTENT)
def sign_out(
    request: Request,
    response: Response,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    session = db.get(ServerSession, request.state.session_id)
    if session is None:
        raise HTTPException(status_code=401, detail="Session is invalid or expired")
    session.revoked_at = datetime.now(UTC)
    db.commit()
    response.delete_cookie("claim_session", path="/")
