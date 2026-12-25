from __future__ import annotations

from dataclasses import dataclass
import hmac

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from .config import get_settings
from .database import get_db
from .models import AuthSession, User, utcnow
from .security import hash_token


@dataclass
class AuthContext:
    user: User
    session: AuthSession


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return (forwarded or (request.client.host if request.client else "unknown"))[:80]


def get_auth_context(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    settings = get_settings()
    token = request.cookies.get(settings.cookie_name)
    if not token:
        raise HTTPException(status_code=401, detail="请先登录")
    session = db.query(AuthSession).filter(AuthSession.token_hash == hash_token(token)).first()
    now = utcnow()
    if not session or session.expires_at <= now:
        if session:
            db.delete(session)
            db.commit()
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    user = db.get(User, session.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="账户不可用")
    if (now - session.last_seen_at).total_seconds() > 300:
        session.last_seen_at = now
    # Close the read transaction before the route performs slow work. Keeping
    # the SQLAlchemy connection checked out for the whole response exhausts the
    # SQLite pool when the browser loads many preview images concurrently.
    db.commit()
    return AuthContext(user=user, session=session)


def require_admin(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    if ctx.user.role != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return ctx


def require_csrf(ctx: AuthContext = Depends(get_auth_context), csrf_token: str | None = Header(default=None, alias="X-CSRF-Token")) -> AuthContext:
    if not csrf_token or not hmac.compare_digest(csrf_token, ctx.session.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF 校验失败，请刷新页面后重试")
    return ctx


def require_admin_csrf(
    ctx: AuthContext = Depends(require_admin),
    csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
) -> AuthContext:
    if not csrf_token or not hmac.compare_digest(csrf_token, ctx.session.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF 校验失败，请刷新页面后重试")
    return ctx
