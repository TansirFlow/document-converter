from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import ProviderConfig, RecognitionJob, utcnow
from ..security import decrypt_secret, iso_dt, local_day_start_utc, validate_outbound_url

QUOTA_CACHE_TTL_SECONDS = 60
_MINERU_QUOTA_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
DEFAULT_PADDLE_DAILY_QUOTA = 20_000
MAX_MANUAL_DAILY_QUOTA = 10_000_000


def invalidate_quota_cache() -> None:
    _MINERU_QUOTA_CACHE.clear()


def manual_daily_quota_pages(config: ProviderConfig | None) -> int | None:
    if not config:
        return None
    try:
        state = json.loads(config.settings_json or "{}")
    except (TypeError, json.JSONDecodeError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    if "manual_daily_quota_pages" in state:
        raw = state.get("manual_daily_quota_pages")
        if isinstance(raw, bool):
            return None
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return None
        return value if 0 < value <= MAX_MANUAL_DAILY_QUOTA else None
    return DEFAULT_PADDLE_DAILY_QUOTA if config.provider == "paddle" else None


def parse_mineru_usage(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("MinerU 返回格式无效")
    if payload.get("code") not in (0, "0", None):
        raise ValueError(str(payload.get("msg") or "MinerU 额度接口返回错误"))
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("MinerU 额度响应缺少 data")
    daily = data.get("daily") if isinstance(data.get("daily"), dict) else {}
    total = data.get("total") if isinstance(data.get("total"), dict) else {}
    daily_used = max(0, int(daily.get("used") or 0))
    raw_left = int(daily.get("left") or 0)
    daily_remaining = max(0, raw_left)
    priority_total = daily_used + raw_left
    daily_total = priority_total if priority_total > 0 else daily_used
    versions = data.get("version") if isinstance(data.get("version"), dict) else {}
    return {
        "dailyUsed": daily_used,
        "dailyRemaining": daily_remaining,
        "dailyTotal": daily_total,
        "dailyFileUsed": max(0, int(daily.get("used_file_num") or 0)),
        "dailyFileLimit": max(0, int(daily.get("allow_file_num") or 0)),
        "totalUsed": max(0, int(total.get("used") or 0)),
        "isPro": bool(data.get("is_pro")),
        "versions": {str(key): str(value) for key, value in versions.items()},
        "overQuota": raw_left < 0,
        "overQuotaPages": max(0, -raw_left),
    }


def _cache_key(config: ProviderConfig) -> str:
    raw = f"{config.base_url}|{config.api_key_encrypted or ''}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


async def _mineru_quota(config: ProviderConfig | None, *, refresh: bool) -> dict[str, Any]:
    base = {
        "provider": "mineru",
        "name": "MinerU",
        "source": "official_api",
    }
    if not config or not config.api_key_encrypted:
        return {**base, "status": "unconfigured", "message": "尚未配置 MinerU API Token", "official": None}
    try:
        token = decrypt_secret(config.api_key_encrypted)
    except RuntimeError:
        return {**base, "status": "error", "message": "无法解密 MinerU Token，请重新保存供应商密钥", "official": None}
    try:
        base_url = validate_outbound_url(
            config.base_url,
            allow_private=get_settings().allow_private_provider_hosts,
        ).rstrip("/")
    except ValueError as exc:
        return {**base, "status": "error", "message": str(exc)[:180], "official": None}
    key = _cache_key(config)
    now = time.monotonic()
    cached = _MINERU_QUOTA_CACHE.get(key)
    if not refresh and cached and now - cached[0] < QUOTA_CACHE_TTL_SECONDS:
        return {**base, "status": "ok", "message": "已读取 MinerU 官方额度", "official": cached[1], "cached": True}
    endpoint = f"{base_url}/api/v4/extract/status"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=5.0), follow_redirects=False, trust_env=False) as client:
            response = await client.get(endpoint, headers=headers)
        if response.status_code in {401, 403}:
            return {**base, "status": "error", "message": "MinerU Token 无效、已过期或无权查询额度", "official": None}
        if 300 <= response.status_code < 400:
            return {**base, "status": "error", "message": f"MinerU 额度接口发生重定向（HTTP {response.status_code}）", "official": None}
        if response.status_code >= 400:
            return {**base, "status": "error", "message": f"MinerU 额度接口暂时异常（HTTP {response.status_code}）", "official": None}
        try:
            payload = response.json()
        except ValueError:
            return {**base, "status": "error", "message": "MinerU 额度接口返回了无法解析的响应", "official": None}
        official = parse_mineru_usage(payload)
    except httpx.HTTPError:
        return {**base, "status": "error", "message": "无法连接 MinerU 额度接口，请检查服务器网络", "official": None}
    except (TypeError, ValueError) as exc:
        return {**base, "status": "error", "message": str(exc)[:180], "official": None}
    _MINERU_QUOTA_CACHE[key] = (now, official)
    return {**base, "status": "ok", "message": "已读取 MinerU 官方额度", "official": official, "cached": False}


def _paddle_quota(config: ProviderConfig | None) -> dict[str, Any]:
    base = {
        "provider": "paddle",
        "name": "PaddleOCR",
        "official": None,
        "manual": None,
        "externalUrl": "https://aistudio.baidu.com/paddleocr",
    }
    if not config or not config.api_key_encrypted:
        return {**base, "source": "manual_config", "status": "unconfigured", "message": "尚未配置 PaddleOCR Access Token"}
    manual_limit = manual_daily_quota_pages(config)
    if manual_limit:
        return {
            **base,
            "source": "manual_config",
            "status": "manual",
            "message": "PaddleOCR 官方 API 不提供实时用量；当前使用管理员手动配置的每日额度，进度与剩余仅按本站已完成任务估算。",
            "manual": {"dailyTotal": manual_limit},
        }
    return {
        **base,
        "source": "official_api",
        "status": "unsupported",
        "message": "PaddleOCR 官方任务 API 未开放额度查询接口，当前 API Key 无法读取 AI Studio 网页中的剩余额度。",
    }


def _local_stats(db: Session, provider: str) -> dict[str, int]:
    today_start = local_day_start_utc(0)
    provider_filter = RecognitionJob.provider == provider
    total_jobs = db.scalar(select(func.count(RecognitionJob.id)).where(provider_filter)) or 0
    today_jobs = db.scalar(select(func.count(RecognitionJob.id)).where(provider_filter, RecognitionJob.created_at >= today_start)) or 0
    total_pages = db.scalar(
        select(func.coalesce(func.sum(RecognitionJob.page_count), 0)).where(provider_filter, RecognitionJob.status == "succeeded")
    ) or 0
    today_pages = db.scalar(
        select(func.coalesce(func.sum(RecognitionJob.page_count), 0)).where(
            provider_filter,
            RecognitionJob.status == "succeeded",
            RecognitionJob.created_at >= today_start,
        )
    ) or 0
    return {
        "totalJobs": int(total_jobs),
        "todayJobs": int(today_jobs),
        "totalPages": int(total_pages),
        "todayPages": int(today_pages),
    }


async def admin_quota_snapshot(db: Session, *, refresh: bool = False) -> dict[str, Any]:
    configs = {config.provider: config for config in db.scalars(select(ProviderConfig)).all()}
    mineru, paddle = await asyncio.gather(
        _mineru_quota(configs.get("mineru"), refresh=refresh),
        asyncio.to_thread(_paddle_quota, configs.get("paddle")),
    )
    for item in (mineru, paddle):
        local = _local_stats(db, str(item["provider"]))
        item["local"] = local
        if item.get("manual"):
            total = int(item["manual"].get("dailyTotal") or 0)
            used = int(local.get("todayPages") or 0)
            remaining = max(0, total - used)
            item["manual"].update({
                "siteTodayUsed": used,
                "siteTodayRemaining": remaining,
                "siteUsagePercent": min(100, round(used * 100 / total, 1)) if total else 0,
            })
        item["checkedAt"] = iso_dt(utcnow())
    return {
        "items": [mineru, paddle],
        "cacheTtlSeconds": QUOTA_CACHE_TTL_SECONDS,
        "checkedAt": iso_dt(utcnow()),
    }