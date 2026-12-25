from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from starlette.concurrency import run_in_threadpool

from ..bootstrap import get_system_setting, provider_models_state, set_system_setting
from ..catalog import PROVIDER_CATALOG
from ..config import get_settings
from ..database import get_db
from ..deps import AuthContext, client_ip, require_admin, require_admin_csrf
from ..models import AuditLog, AuthSession, ProviderConfig, RecognitionJob, User, utcnow
from ..schemas import (
    AdminUserCreateRequest,
    AdminUserResetPasswordRequest,
    ProviderUpdateRequest,
    SystemSettingsRequest,
    TestProviderRequest,
    UserStatusRequest,
)
from ..security import (
    decrypt_secret,
    encrypt_secret,
    hash_password,
    iso_dt,
    local_date_str,
    local_day_start_utc,
    local_timezone,
    mask_api_key_encrypted,
    validate_email,
    validate_outbound_url,
    validate_password,
)
from ..serializers import job_public, user_public
from ..services.quota import admin_quota_snapshot, invalidate_quota_cache, manual_daily_quota_pages

router = APIRouter(prefix="/api/admin", tags=["admin"])
_STORAGE_CACHE: tuple[float, int] = (0.0, 0)
_STORAGE_CACHE_TTL = 30.0


def _validate_http_url(url: str) -> str:
    try:
        return validate_outbound_url(url, allow_private=get_settings().allow_private_provider_hosts).rstrip("/")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _audit(db: Session, ctx: AuthContext, request: Request, action: str, target_type: str, target_id: str, detail: dict[str, Any] | None = None) -> None:
    db.add(AuditLog(
        actor_user_id=ctx.user.id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        detail_json=json.dumps(detail or {}, ensure_ascii=False),
        ip_address=client_ip(request),
    ))


def _provider_admin_view(config: ProviderConfig) -> dict[str, Any]:
    meta = PROVIDER_CATALOG.get(config.provider)
    if not meta:
        raise HTTPException(status_code=404, detail="供应商不存在")
    state = provider_models_state(config)
    disabled = set(state["disabled_models"])
    models: list[dict[str, Any]] = []
    for feature in meta["features"]:
        for model in feature["models"]:
            key = f"{config.provider}:{feature['id']}:{model['id']}"
            models.append({
                "key": key,
                "provider": config.provider,
                "featureId": feature["id"],
                "featureName": feature["name"],
                "requiresToken": bool(feature.get("requires_token")),
                "modelId": model["id"],
                "modelName": model["name"],
                "disabled": key in disabled,
            })
    return {
        "provider": config.provider,
        "name": meta["name"],
        "eyebrow": meta["eyebrow"],
        "description": meta["description"],
        "enabled": config.enabled,
        "baseUrl": config.base_url,
        "hasKey": bool(config.api_key_encrypted),
        "maskedKey": mask_api_key_encrypted(config.api_key_encrypted),
        "disabledModels": sorted(disabled),
        "manualDailyQuotaPages": manual_daily_quota_pages(config),
        "models": models,
        "updatedAt": iso_dt(config.updated_at),
    }


def _job_stats(db: Session) -> dict[str, Any]:
    status_rows = db.execute(select(RecognitionJob.status, func.count(RecognitionJob.id)).group_by(RecognitionJob.status)).all()
    status_counts = {str(status): int(count) for status, count in status_rows}
    total_jobs = sum(status_counts.values())
    succeeded = status_counts.get("succeeded", 0)
    failed = status_counts.get("failed", 0)
    completed = succeeded + failed
    today_start = local_day_start_utc(0)
    jobs_today = db.scalar(select(func.count(RecognitionJob.id)).where(RecognitionJob.created_at >= today_start)) or 0
    active = status_counts.get("queued", 0) + status_counts.get("submitting", 0) + status_counts.get("processing", 0)
    return {
        "totalJobs": total_jobs,
        "succeeded": succeeded,
        "failed": failed,
        "cancelled": status_counts.get("cancelled", 0),
        "active": active,
        "jobsToday": int(jobs_today),
        "successRate": round(succeeded * 100 / completed, 1) if completed else 0,
    }


def _storage_bytes_uncached() -> int:
    settings = get_settings()
    total = 0
    for root in (settings.upload_dir, settings.result_dir):
        if not root.exists():
            continue
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(dirpath, name))
                except OSError:
                    pass
    return total


def _storage_bytes_cached() -> int:
    global _STORAGE_CACHE
    now = time.monotonic()
    if now - _STORAGE_CACHE[0] < _STORAGE_CACHE_TTL:
        return _STORAGE_CACHE[1]
    size = _storage_bytes_uncached()
    _STORAGE_CACHE = (now, size)
    return size


@router.get("/overview")
async def overview(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    users_total = db.scalar(select(func.count(User.id))) or 0
    enabled_users = db.scalar(select(func.count(User.id)).where(User.is_active.is_(True))) or 0
    seven_days_ago = utcnow() - timedelta(days=7)
    new_users_7d = db.scalar(select(func.count(User.id)).where(User.created_at >= seven_days_ago)) or 0
    stats = _job_stats(db)

    pages = int(
        db.scalar(
            select(func.coalesce(func.sum(RecognitionJob.page_count), 0)).where(RecognitionJob.status == "succeeded")
        )
        or 0
    )
    avg_duration = db.scalar(
        select(func.avg(RecognitionJob.duration_ms)).where(RecognitionJob.duration_ms.is_not(None), RecognitionJob.duration_ms > 0)
    )
    average_duration_ms = round(float(avg_duration)) if avg_duration else 0

    provider_rows = db.execute(
        select(
            RecognitionJob.provider,
            func.count(RecognitionJob.id),
            func.coalesce(func.sum(case((RecognitionJob.status == "succeeded", 1), else_=0)), 0),
            func.coalesce(func.sum(case((RecognitionJob.status == "failed", 1), else_=0)), 0),
        ).group_by(RecognitionJob.provider)
    ).all()
    provider_total = {str(p): int(total) for p, total, _, _ in provider_rows}
    provider_success = {str(p): int(succ) for p, _, succ, _ in provider_rows}
    provider_failed = {str(p): int(fail) for p, _, _, fail in provider_rows}

    breakdown_rows = db.execute(
        select(
            RecognitionJob.provider,
            RecognitionJob.feature,
            RecognitionJob.model,
            RecognitionJob.status,
            func.count(RecognitionJob.id).label("cnt"),
        )
        .group_by(RecognitionJob.provider, RecognitionJob.feature, RecognitionJob.model, RecognitionJob.status)
        .order_by(func.count(RecognitionJob.id).desc())
        .limit(24)
    ).all()
    model_breakdown = [
        {"provider": str(p), "feature": str(f), "model": str(m), "status": str(s), "count": int(c)}
        for p, f, m, s, c in breakdown_rows
    ]

    tz = local_timezone()
    today_local = datetime.now(tz).date()
    timeline_days = [(today_local - timedelta(days=13 - i)).isoformat() for i in range(14)]
    timeline_map = {day: {"date": day, "total": 0, "succeeded": 0, "failed": 0} for day in timeline_days}
    window_start_utc = local_day_start_utc(13)
    recent_window_rows = db.execute(
        select(RecognitionJob.created_at, RecognitionJob.status).where(RecognitionJob.created_at >= window_start_utc)
    ).all()
    for created_at, job_status in recent_window_rows:
        day = local_date_str(created_at)
        if day in timeline_map:
            timeline_map[day]["total"] += 1
            if job_status == "succeeded":
                timeline_map[day]["succeeded"] += 1
            elif job_status == "failed":
                timeline_map[day]["failed"] += 1

    provider_names = {"mineru": "MinerU", "paddle": "PaddleOCR", "local": "文档工具箱"}
    provider_summary = []
    for provider in ("mineru", "paddle", "local"):
        succ = provider_success.get(provider, 0)
        fail = provider_failed.get(provider, 0)
        completed = succ + fail
        provider_summary.append({
            "provider": provider,
            "name": provider_names.get(provider, PROVIDER_CATALOG.get(provider, {}).get("name", provider)),
            "total": provider_total.get(provider, 0),
            "succeeded": succ,
            "failed": fail,
            "successRate": round(succ * 100 / completed, 1) if completed else 0,
        })
    recent_jobs = db.scalars(
        select(RecognitionJob).options(selectinload(RecognitionJob.user)).order_by(RecognitionJob.created_at.desc()).limit(8)
    ).all()
    recent_users = db.scalars(select(User).order_by(User.created_at.desc()).limit(6)).all()
    recent_user_ids = [user.id for user in recent_users]
    user_job_counts: dict[int, int] = {}
    if recent_user_ids:
        user_job_counts = {
            int(uid): int(cnt)
            for uid, cnt in db.execute(
                select(RecognitionJob.user_id, func.count(RecognitionJob.id))
                .where(RecognitionJob.user_id.in_(recent_user_ids))
                .group_by(RecognitionJob.user_id)
            ).all()
        }
    storage_bytes = await run_in_threadpool(_storage_bytes_cached)
    return {
        "users": {"total": int(users_total), "active": int(enabled_users), "new7d": int(new_users_7d)},
        "jobs": stats,
        "pagesProcessed": pages,
        "averageDurationMs": average_duration_ms,
        "storageBytes": storage_bytes,
        "providerSummary": provider_summary,
        "modelBreakdown": model_breakdown,
        "timeline": [timeline_map[d] for d in timeline_days],
        "recentJobs": [job_public(job, include_user=True) for job in recent_jobs],
        "recentUsers": [
            {**user_public(user), "jobCount": int(user_job_counts.get(user.id, 0))}
            for user in recent_users
        ],
    }


@router.get("/users")
def list_users(
    query: str = Query(default="", max_length=120),
    status: str = Query(default="", max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
):
    filters = []
    if query.strip():
        term = f"%{query.strip()}%"
        filters.append(or_(User.email.ilike(term), User.name.ilike(term)))
    if status == "active":
        filters.append(User.is_active.is_(True))
    elif status == "disabled":
        filters.append(User.is_active.is_(False))
    total = db.scalar(select(func.count(User.id)).where(*filters)) or 0
    users = db.scalars(
        select(User).where(*filters).order_by(User.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    user_ids = [user.id for user in users]
    stats_by_user: dict[int, tuple[int, int]] = {}
    if user_ids:
        rows = db.execute(
            select(
                RecognitionJob.user_id,
                func.count(RecognitionJob.id),
                func.coalesce(func.sum(case((RecognitionJob.status == "succeeded", 1), else_=0)), 0),
            )
            .where(RecognitionJob.user_id.in_(user_ids))
            .group_by(RecognitionJob.user_id)
        ).all()
        stats_by_user = {int(uid): (int(cnt), int(succ)) for uid, cnt, succ in rows}
    result = []
    for user in users:
        job_count, succeeded = stats_by_user.get(user.id, (0, 0))
        result.append({**user_public(user), "jobCount": job_count, "succeededCount": succeeded})
    return {"total": int(total), "page": page, "pageSize": page_size, "items": result}


@router.post("/users")
def create_user(
    payload: AdminUserCreateRequest,
    request: Request,
    ctx: AuthContext = Depends(require_admin_csrf),
    db: Session = Depends(get_db),
):
    try:
        email = validate_email(payload.email)
        validate_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写显示名称")
    role = payload.role.strip().lower()
    if role not in {"user", "admin"}:
        raise HTTPException(status_code=400, detail="角色只能是普通用户或管理员")
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="该邮箱已存在")
    user = User(email=email, name=name, password_hash=hash_password(payload.password), role=role, is_active=payload.is_active)
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该邮箱已存在") from exc
    _audit(db, ctx, request, "admin.user.create", "user", str(user.id), {"email": email, "role": role, "isActive": payload.is_active})
    db.commit()
    return {"user": user_public(user)}


@router.patch("/users/{user_id}")
def update_user_status(
    user_id: int,
    payload: UserStatusRequest,
    request: Request,
    ctx: AuthContext = Depends(require_admin_csrf),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if payload.is_active is None and payload.role is None:
        raise HTTPException(status_code=400, detail="未提供需要修改的字段")

    changes: dict[str, Any] = {}
    if payload.role is not None:
        next_role = payload.role.strip().lower()
        if next_role not in {"user", "admin"}:
            raise HTTPException(status_code=400, detail="角色只能是普通用户或管理员")
        if user.id == ctx.user.id and next_role != "admin":
            raise HTTPException(status_code=400, detail="不能撤销当前管理员账户的管理员权限")
        if user.role == "admin" and user.is_active and next_role != "admin":
            active_admins = db.scalar(select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True))) or 0
            if active_admins <= 1:
                raise HTTPException(status_code=400, detail="不能撤销唯一管理员的权限")
        user.role = next_role
        changes["role"] = next_role

    if payload.is_active is not None:
        if user.id == ctx.user.id and not payload.is_active:
            raise HTTPException(status_code=400, detail="不能停用当前管理员账户")
        if user.role == "admin" and user.is_active and not payload.is_active:
            active_admins = db.scalar(select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True))) or 0
            if active_admins <= 1:
                raise HTTPException(status_code=400, detail="不能停用唯一的管理员账户")
        user.is_active = payload.is_active
        changes["isActive"] = payload.is_active
        if not payload.is_active:
            for session in db.scalars(select(AuthSession).where(AuthSession.user_id == user.id)).all():
                db.delete(session)

    _audit(db, ctx, request, "admin.user.update", "user", str(user.id), changes)
    db.commit()
    return {"user": user_public(user)}


@router.post("/users/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    payload: AdminUserResetPasswordRequest,
    request: Request,
    ctx: AuthContext = Depends(require_admin_csrf),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.id == ctx.user.id:
        raise HTTPException(status_code=400, detail="修改当前登录管理员的密码请前往账户中心")
    try:
        validate_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    user.password_hash = hash_password(payload.new_password)
    sessions = db.scalars(select(AuthSession).where(AuthSession.user_id == user.id)).all()
    for session in sessions:
        db.delete(session)
    _audit(db, ctx, request, "admin.user.reset_password", "user", str(user.id), {"email": user.email, "revokedSessions": len(sessions)})
    db.commit()
    return {"ok": True, "revokedSessions": len(sessions)}


@router.get("/jobs")
def list_all_jobs(
    status: str = Query(default="", max_length=30),
    provider: str = Query(default="", max_length=40),
    query: str = Query(default="", max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
):
    filters = []
    if status:
        filters.append(RecognitionJob.status == status)
    if provider:
        filters.append(RecognitionJob.provider == provider)
    if query.strip():
        term = f"%{query.strip()}%"
        filters.append(or_(RecognitionJob.original_filename.ilike(term), RecognitionJob.model.ilike(term), RecognitionJob.id.ilike(term), User.email.ilike(term), User.name.ilike(term)))
    base = select(RecognitionJob).options(selectinload(RecognitionJob.user)).join(User, User.id == RecognitionJob.user_id).where(*filters)
    count_query = select(func.count(RecognitionJob.id)).join(User, User.id == RecognitionJob.user_id).where(*filters)
    total = db.scalar(count_query) or 0
    rows = db.scalars(base.order_by(RecognitionJob.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"total": int(total), "page": page, "pageSize": page_size, "items": [job_public(job, include_user=True) for job in rows]}


@router.get("/quotas")
async def provider_quotas(
    refresh: bool = Query(default=False),
    _ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return await admin_quota_snapshot(db, refresh=refresh)


@router.get("/providers")
def list_providers(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    configs = db.scalars(select(ProviderConfig)).all()
    by_name = {item.provider: item for item in configs}
    return {"items": [_provider_admin_view(by_name[name]) for name in PROVIDER_CATALOG if name in by_name]}


@router.put("/providers/{provider}")
def update_provider(
    provider: str,
    payload: ProviderUpdateRequest,
    request: Request,
    ctx: AuthContext = Depends(require_admin_csrf),
    db: Session = Depends(get_db),
):
    if provider not in PROVIDER_CATALOG:
        raise HTTPException(status_code=404, detail="供应商不存在")
    config = db.get(ProviderConfig, provider)
    if not config:
        raise HTTPException(status_code=404, detail="供应商配置不存在")
    base_url = _validate_http_url(payload.base_url)
    valid_keys = {f"{provider}:{feature['id']}:{model['id']}" for feature in PROVIDER_CATALOG[provider]["features"] for model in feature["models"]}
    disabled = sorted(set(payload.disabled_models) & valid_keys)
    config.enabled = payload.enabled
    config.base_url = base_url
    settings_state = provider_models_state(config).get("raw")
    if not isinstance(settings_state, dict):
        settings_state = {}
    settings_state["disabled_models"] = disabled
    if provider == "paddle" and payload.manual_daily_quota_pages is not None:
        settings_state["manual_daily_quota_pages"] = int(payload.manual_daily_quota_pages)
    config.settings_json = json.dumps(settings_state, ensure_ascii=False)
    key_changed = False
    if payload.api_key is not None and payload.api_key.strip():
        config.api_key_encrypted = encrypt_secret(payload.api_key.strip())
        key_changed = True
    elif payload.clear_api_key:
        config.api_key_encrypted = None
        key_changed = True
    config.updated_by = ctx.user.id
    config.updated_at = utcnow()
    if provider == "mineru":
        invalidate_quota_cache()
    _audit(db, ctx, request, "admin.provider.update", "provider", provider, {
        "enabled": config.enabled,
        "baseUrl": base_url,
        "keyChanged": key_changed,
        "disabledModels": disabled,
        "manualDailyQuotaPages": manual_daily_quota_pages(config) if provider == "paddle" else None,
    })
    db.commit()
    return {"provider": _provider_admin_view(config)}


@router.post("/providers/{provider}/test")
async def test_provider(
    provider: str,
    payload: TestProviderRequest,
    request: Request,
    ctx: AuthContext = Depends(require_admin_csrf),
    db: Session = Depends(get_db),
):
    if provider not in PROVIDER_CATALOG:
        raise HTTPException(status_code=404, detail="供应商不存在")
    config = db.get(ProviderConfig, provider)
    if not config:
        raise HTTPException(status_code=404, detail="供应商配置不存在")
    base_url = _validate_http_url(payload.base_url or config.base_url)
    saved_parsed = urlparse(config.base_url)
    target_parsed = urlparse(base_url)
    saved_origin = (saved_parsed.scheme, saved_parsed.hostname, saved_parsed.port)
    target_origin = (target_parsed.scheme, target_parsed.hostname, target_parsed.port)
    raw_api_key = (payload.api_key or "").strip()
    if (payload.base_url or "").strip() and target_origin != saved_origin and not raw_api_key:
        raise HTTPException(status_code=400, detail="测试新接口地址时请同时填写 API Key，系统不会向未保存地址发送已有密钥")
    token = raw_api_key
    if not token and config.api_key_encrypted:
        try:
            token = decrypt_secret(config.api_key_encrypted)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not token:
        raise HTTPException(status_code=400, detail="请先填写 API Key，或保存已有密钥后再测试")
    _audit(
        db,
        ctx,
        request,
        "admin.provider.test",
        "provider",
        provider,
        {"baseUrl": base_url, "usingSavedKey": not bool(raw_api_key)},
    )
    db.commit()
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False) as client:
            if provider == "mineru":
                response = await client.get(
                    f"{base_url}/api/v4/extract/task/00000000-0000-0000-0000-000000000000",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
            else:
                response = await client.get(
                    f"{base_url}/api/v2/ocr/jobs/__connection_check__",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
    except httpx.HTTPError:
        return {"ok": False, "message": "无法连接接口地址，请检查服务器网络和 Base URL"}
    content_type = response.headers.get("content-type", "")
    if response.status_code in {401, 403}:
        return {"ok": False, "message": "鉴权失败：API Key 无效、已过期或没有权限"}
    if 300 <= response.status_code < 400:
        return {"ok": False, "message": f"接口地址发生重定向（HTTP {response.status_code}），请填写最终的接口地址"}
    if "json" not in content_type.lower():
        return {"ok": False, "message": f"接口可达（HTTP {response.status_code}），但返回内容不是预期的 API JSON"}
    if response.status_code >= 500:
        return {"ok": False, "message": f"供应商服务暂时异常（HTTP {response.status_code}）"}
    return {"ok": True, "message": f"连接成功，凭证已通过验证（探测请求返回 HTTP {response.status_code}）"}


@router.get("/settings")
def get_admin_settings(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    server_max = get_settings().max_upload_mb
    return {"settings": {
        "siteName": get_system_setting(db, "site_name", "页流 DocFlow"),
        "siteTagline": get_system_setting(db, "site_tagline", "让每一页文档，都变成可用的数据。"),
        "allowRegistration": get_system_setting(db, "allow_registration", "true").lower() == "true",
        "maxUploadMb": int(get_system_setting(db, "max_upload_mb", str(server_max))),
        "serverMaxUploadMb": server_max,
    }}


@router.put("/settings")
def update_admin_settings(
    payload: SystemSettingsRequest,
    request: Request,
    ctx: AuthContext = Depends(require_admin_csrf),
    db: Session = Depends(get_db),
):
    if payload.max_upload_mb > get_settings().max_upload_mb:
        raise HTTPException(status_code=400, detail=f"站点上传上限不能超过服务器上限 {get_settings().max_upload_mb} MB")
    set_system_setting(db, "site_name", payload.site_name.strip())
    set_system_setting(db, "site_tagline", payload.site_tagline.strip())
    set_system_setting(db, "allow_registration", "true" if payload.allow_registration else "false")
    set_system_setting(db, "max_upload_mb", str(payload.max_upload_mb))
    _audit(db, ctx, request, "admin.settings.update", "system", "settings", payload.model_dump())
    db.commit()
    return get_admin_settings(ctx, db)


@router.get("/audit")
def audit_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_db),
):
    total = db.scalar(select(func.count(AuditLog.id))) or 0
    rows = db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    actor_ids = sorted({row.actor_user_id for row in rows if row.actor_user_id is not None})
    actors: dict[int, tuple[str, str]] = {}
    if actor_ids:
        for uid, email, name in db.execute(select(User.id, User.email, User.name).where(User.id.in_(actor_ids))).all():
            actors[int(uid)] = (str(email), str(name))
    items = []
    for row in rows:
        email, name = actors.get(row.actor_user_id or -1, ("", ""))
        try:
            detail = json.loads(row.detail_json or "{}")
            if not isinstance(detail, dict):
                detail = {}
        except json.JSONDecodeError:
            detail = {}
        items.append({
            "id": row.id,
            "actorUserId": row.actor_user_id,
            "actorEmail": email or None,
            "actorName": name or None,
            "action": row.action,
            "targetType": row.target_type,
            "targetId": row.target_id,
            "detail": detail,
            "ipAddress": row.ip_address,
            "createdAt": iso_dt(row.created_at),
        })
    return {
        "total": int(total),
        "page": page,
        "pageSize": page_size,
        "items": items,
    }
