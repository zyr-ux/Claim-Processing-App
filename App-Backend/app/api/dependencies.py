import hmac
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ServerSession, User
from app.db.session import get_db
from app.core.security import secret_digest


@dataclass(frozen=True)
class Actor:
    id: str
    role: str
    insurer_id: str | None


def get_actor(request: Request, db: Session = Depends(get_db)) -> Actor:
    token = request.cookies.get("claim_session")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    token_hash = secret_digest(token)
    session = db.scalar(
        select(ServerSession).where(ServerSession.token_hash == token_hash)
    )
    if not session or session.revoked_at or session.expires_at <= datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is invalid or expired",
        )
    user = db.get(User, session.user_id)
    if not user or not user.active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is invalid or expired",
        )
    request.state.session_id = session.id
    return Actor(user.id, user.role, user.insurer_id)


def require_csrf(
    request: Request,
    actor: Actor = Depends(get_actor),
    csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    db: Session = Depends(get_db),
) -> Actor:
    session_id = getattr(request.state, "session_id", None)
    session = db.get(ServerSession, session_id) if session_id else None
    if not session or not csrf_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed"
        )
    candidate = secret_digest(csrf_token)
    if not hmac.compare_digest(candidate, session.csrf_hash):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed"
        )
    return actor


def require_roles(*roles: str):
    def dependency(actor: Actor = Depends(get_actor)) -> Actor:
        if actor.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role"
            )
        return actor

    return dependency
