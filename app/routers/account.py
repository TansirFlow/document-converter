from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..deps import AuthContext, client_ip, require_csrf, get_auth_context
from ..models import AuditLog, AuthSession, RecognitionJob, User, utcnow
from ..schemas import AccountDeleteRequest, PasswordChangeRequest, ProfileUpdateRequest
from ..security import hash_password, iso_dt, validate_password, verify_password
from ..serializers import job_public, user_public

router = APIRouter(prefix="/api/account", tags=["account"])


def _remove_job_files(job_ids: list[str]) -> None:
    settings = get_settings()
    for root in (settings.upload_dir, settings.result_dir):
        root_resolved = root.resolve()
        for job_id in job_ids:
            target = (root / job_id).resolve()
            if target.is_relative_to(root_resolved) and target.exists() and target.is_dir():
                shutil.rmtree(target, ignore_errors=True)


@router.get("/overview")
def overview(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    rows = db.execute(
        select(RecognitionJob.status, func.count(RecognitionJob.id)).where(RecognitionJob.user_id == ctx.user.id).group_by(RecognitionJob.status)
    ).all()
    counts = {status: int(count) for status, count in rows}
    recent = db.scalars(
        select(RecognitionJob).where(RecognitionJob.user_id == ctx.user.id).order_by(RecognitionJob.created_at.desc()).limit(6)
    ).all()
    total_jobs = sum(counts.values())
    succeeded = counts.get("succeeded", 0)
    failed = counts.get("failed", 0)
    completed = succeeded + failed
    success_rate = round(succeeded * 100 / completed, 1) if completed else 0
    return {
        "user": user_public(ctx.user),
        "stats": {
            "totalJobs": total_jobs,
            "succeeded": succeeded,
            "failed": failed,
            "active": counts.get("queued", 0) + counts.get("submitting", 0) + counts.get("processing", 0),
            "successRate": success_rate,
        },
        "recentJobs": [job_public(job) for job in recent],
    }


@router.patch("/profile")
def update_profile(
    payload: ProfileUpdateRequest,
    request: Request,
    ctx: AuthContext = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="显示名称不能为空")
    ctx.user.name = name
    db.add(AuditLog(
        actor_user_id=ctx.user.id, action="account.profile.update", target_type="user", target_id=str(ctx.user.id),
        detail_json="{}", ip_address=client_ip(request)
    ))
    db.commit()
    return {"user": user_public(ctx.user)}


@router.post("/password")
def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    ctx: AuthContext = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, ctx.user.password_hash):
        raise HTTPException(status_code=400, detail="当前密码不正确")
    try:
        validate_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=400, detail="新密码不能与当前密码相同")
    ctx.user.password_hash = hash_password(payload.new_password)
    revoked = 0
    if payload.logout_other_sessions:
        others = db.scalars(
            select(AuthSession).where(AuthSession.user_id == ctx.user.id, AuthSession.id != ctx.session.id)
        ).all()
        revoked = len(others)
        for session in others:
            db.delete(session)
    db.add(AuditLog(
        actor_user_id=ctx.user.id, action="account.password.change", target_type="user", target_id=str(ctx.user.id),
        detail_json=json.dumps({"revokedOtherSessions": revoked}), ip_address=client_ip(request)
    ))
    db.commit()
    return {"ok": True, "revokedOtherSessions": revoked}


@router.get("/sessions")
def list_sessions(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    now = utcnow()
    sessions = db.scalars(
        select(AuthSession)
        .where(AuthSession.user_id == ctx.user.id, AuthSession.expires_at > now)
        .order_by(AuthSession.last_seen_at.desc())
    ).all()
    return {
        "items": [
            {
                "id": item.id,
                "current": item.id == ctx.session.id,
                "ipAddress": item.ip_address,
                "userAgent": item.user_agent,
                "createdAt": iso_dt(item.created_at),
                "lastSeenAt": iso_dt(item.last_seen_at),
                "expiresAt": iso_dt(item.expires_at),
            }
            for item in sessions
        ]
    }


@router.delete("/sessions/{session_id}")
def revoke_session(
    session_id: int,
    request: Request,
    ctx: AuthContext = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    target = db.get(AuthSession, session_id)
    if not target or target.user_id != ctx.user.id:
        raise HTTPException(status_code=404, detail="会话不存在")
    if target.id == ctx.session.id:
        raise HTTPException(status_code=400, detail="当前会话请使用退出登录")
    db.delete(target)
    db.add(AuditLog(
        actor_user_id=ctx.user.id, action="account.session.revoke", target_type="session", target_id=str(session_id),
        detail_json="{}", ip_address=client_ip(request)
    ))
    db.commit()
    return {"ok": True}


@router.post("/sessions/revoke-others")
def revoke_other_sessions(
    request: Request,
    ctx: AuthContext = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    others = db.scalars(
        select(AuthSession).where(AuthSession.user_id == ctx.user.id, AuthSession.id != ctx.session.id)
    ).all()
    for session in others:
        db.delete(session)
    db.add(AuditLog(
        actor_user_id=ctx.user.id, action="account.sessions.revoke_others", target_type="user", target_id=str(ctx.user.id),
        detail_json=json.dumps({"count": len(others)}), ip_address=client_ip(request)
    ))
    db.commit()
    return {"ok": True, "revoked": len(others)}


@router.delete("")
def delete_account(
    payload: AccountDeleteRequest,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.password, ctx.user.password_hash):
        raise HTTPException(status_code=400, detail="密码不正确")
    if ctx.user.role == "admin":
        admin_count = db.scalar(select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True))) or 0
        if admin_count <= 1:
            raise HTTPException(status_code=400, detail="不能删除唯一的管理员账号")
    active_jobs = db.scalar(
        select(func.count(RecognitionJob.id)).where(
            RecognitionJob.user_id == ctx.user.id,
            RecognitionJob.status.in_(["queued", "submitting", "processing"]),
        )
    ) or 0
    if active_jobs > 0:
        raise HTTPException(status_code=409, detail="当前仍有正在进行的任务，请先取消或等待完成后再删除账户")
    job_ids = list(db.scalars(select(RecognitionJob.id).where(RecognitionJob.user_id == ctx.user.id)).all())
    user_id = ctx.user.id
    db.delete(ctx.user)
    db.add(AuditLog(
        actor_user_id=None, action="account.delete", target_type="user", target_id=str(user_id),
        detail_json=json.dumps({"deletedBySelf": True, "email": ctx.user.email}), ip_address=client_ip(request)
    ))
    db.commit()
    _remove_job_files(job_ids)
    settings = get_settings()
    response.delete_cookie(key=settings.cookie_name, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax")
    return {"ok": True}
