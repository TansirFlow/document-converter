from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..bootstrap import get_system_setting
from ..config import get_settings
from ..database import get_db
from ..deps import AuthContext, client_ip, get_auth_context, require_csrf
from ..models import AuditLog, AuthSession, User, utcnow
from ..schemas import LoginRequest, RegisterRequest
from ..security import (
    hash_password,
    hash_token,
    new_csrf_token,
    new_session_token,
    normalize_email,
    validate_email,
    validate_password,
    verify_password,
)
from ..serializers import user_public

router = APIRouter(prefix="/api/auth", tags=["auth"])
_rate_lock = threading.Lock()
_failed_logins: dict[str, deque[float]] = defaultdict(deque)
_failed_login_ips: dict[str, deque[float]] = defaultdict(deque)
_failed_login_emails: dict[str, deque[float]] = defaultdict(deque)
_register_attempts: dict[str, deque[float]] = defaultdict(deque)
_MAX_RATE_KEYS = 4096


def _prune_bucket_unlocked(store: dict[str, deque[float]], window_seconds: float) -> None:
    if len(store) < _MAX_RATE_KEYS:
        return
    cutoff = time.time() - window_seconds
    stale = [k for k, dq in store.items() if not dq or dq[-1] < cutoff]
    for k in stale:
        store.pop(k, None)
    while len(store) >= _MAX_RATE_KEYS:
        store.pop(next(iter(store)), None)


def _too_many_in_bucket_unlocked(store: dict[str, deque[float]], key: str, limit: int, window_seconds: float) -> bool:
    dq = store.get(key)
    if not dq:
        return False
    cutoff = time.time() - window_seconds
    while dq and dq[0] < cutoff:
        dq.popleft()
    if not dq:
        store.pop(key, None)
        return False
    return len(dq) >= limit


def _record_in_bucket_unlocked(store: dict[str, deque[float]], key: str, window_seconds: float) -> None:
    _prune_bucket_unlocked(store, window_seconds)
    store[key].append(time.time())


def _too_many_in_bucket(store: dict[str, deque[float]], key: str, limit: int, window_seconds: float) -> bool:
    with _rate_lock:
        return _too_many_in_bucket_unlocked(store, key, limit, window_seconds)


def _record_in_bucket(store: dict[str, deque[float]], key: str, window_seconds: float) -> None:
    with _rate_lock:
        _record_in_bucket_unlocked(store, key, window_seconds)


def _too_many_attempts(key: str, ip: str, email: str = "") -> bool:
    with _rate_lock:
        return (
            _too_many_in_bucket_unlocked(_failed_logins, key, 8, 600)
            or _too_many_in_bucket_unlocked(_failed_login_ips, ip, 30, 600)
            or (bool(email) and _too_many_in_bucket_unlocked(_failed_login_emails, email, 20, 900))
        )


def _record_failed_login(key: str, ip: str, email: str = "") -> None:
    with _rate_lock:
        _record_in_bucket_unlocked(_failed_logins, key, 600)
        _record_in_bucket_unlocked(_failed_login_ips, ip, 600)
        if email:
            _record_in_bucket_unlocked(_failed_login_emails, email, 900)


def _clear_failed_login(key: str) -> None:
    with _rate_lock:
        _failed_logins.pop(key, None)


def _set_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _clear_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(key=settings.cookie_name, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax")


def _create_session(db: Session, user: User, request: Request, response: Response) -> tuple[str, AuthSession]:
    settings = get_settings()
    raw_token = new_session_token()
    csrf = new_csrf_token()
    now = utcnow()
    session = AuthSession(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        csrf_token=csrf,
        ip_address=client_ip(request),
        user_agent=(request.headers.get("user-agent") or "")[:500],
        created_at=now,
        last_seen_at=now,
        expires_at=now.replace(microsecond=0) + timedelta(hours=settings.session_ttl_hours),
    )
    db.add(session)
    db.flush()
    _set_cookie(response, raw_token)
    return csrf, session


def _audit(db: Session, user_id: int | None, action: str, request: Request, target_id: str = "", detail: dict | None = None) -> None:
    import json

    db.add(AuditLog(
        actor_user_id=user_id,
        action=action,
        target_type="auth",
        target_id=target_id,
        detail_json=json.dumps(detail or {}, ensure_ascii=False),
        ip_address=client_ip(request),
    ))


@router.post("/register")
def register(payload: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    if _too_many_in_bucket(_register_attempts, ip, 10, 3600):
        raise HTTPException(status_code=429, detail="注册请求过于频繁，请稍后再试")
    site_allow = get_system_setting(db, "allow_registration", "true").lower() == "true"
    user_count = db.scalar(select(func.count(User.id))) or 0
    if not site_allow and user_count > 0:
        raise HTTPException(status_code=403, detail="当前已关闭新用户注册")
    try:
        email = validate_email(payload.email)
        validate_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写显示名称")
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="该邮箱已注册")
    _record_in_bucket(_register_attempts, ip, 3600)
    role = "admin" if user_count == 0 else "user"
    user = User(email=email, name=name, password_hash=hash_password(payload.password), role=role, is_active=True, last_login_at=utcnow())
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该邮箱已注册") from exc
    csrf, session = _create_session(db, user, request, response)
    _audit(db, user.id, "auth.register", request, str(user.id), {"role": role})
    db.commit()
    return {"user": user_public(user), "csrfToken": csrf, "sessionId": session.id}


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    email = normalize_email(payload.email)
    ip = client_ip(request)
    limit_key = f"{ip}:{email}"
    if _too_many_attempts(limit_key, ip, email):
        raise HTTPException(status_code=429, detail="登录失败次数过多，请 10 分钟后再试")
    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(payload.password, user.password_hash):
        _record_failed_login(limit_key, ip, email)
        raise HTTPException(status_code=401, detail="邮箱或密码不正确")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="账户已被管理员停用")
    _clear_failed_login(limit_key)
    user.last_login_at = utcnow()
    csrf, session = _create_session(db, user, request, response)
    _audit(db, user.id, "auth.login", request, str(user.id))
    db.commit()
    return {"user": user_public(user), "csrfToken": csrf, "sessionId": session.id}


@router.post("/logout")
def logout(request: Request, response: Response, ctx: AuthContext = Depends(require_csrf), db: Session = Depends(get_db)):
    _audit(db, ctx.user.id, "auth.logout", request, str(ctx.user.id))
    db.delete(ctx.session)
    db.commit()
    _clear_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(ctx: AuthContext = Depends(get_auth_context)):
    return {"user": user_public(ctx.user), "csrfToken": ctx.session.csrf_token, "sessionId": ctx.session.id}
