from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .catalog import DEFAULT_BASE_URLS, all_model_keys
from .config import get_settings
from .models import ProviderConfig, SystemSetting, User
from .security import encrypt_secret, hash_password

DEFAULT_SYSTEM_SETTINGS = {
    "site_name": "页流 DocFlow",
    "site_tagline": "让每一页文档，都变成可用的数据。",
    "allow_registration": "true",
    "max_upload_mb": "205",
}


def get_system_setting(db: Session, key: str, default: str = "") -> str:
    item = db.get(SystemSetting, key)
    return item.value if item else default


def set_system_setting(db: Session, key: str, value: str) -> None:
    item = db.get(SystemSetting, key)
    if item:
        item.value = value
    else:
        db.add(SystemSetting(key=key, value=value))


def provider_models_state(config: ProviderConfig) -> dict[str, Any]:
    try:
        state = json.loads(config.settings_json or "{}")
    except json.JSONDecodeError:
        state = {}
    disabled = state.get("disabled_models") or []
    return {"disabled_models": sorted(set(str(x) for x in disabled)), "raw": state}


def bootstrap_database(db: Session) -> None:
    settings = get_settings()

    for key, value in DEFAULT_SYSTEM_SETTINGS.items():
        if db.get(SystemSetting, key) is None:
            db.add(SystemSetting(key=key, value=value))

    for provider, base_url in DEFAULT_BASE_URLS.items():
        config = db.get(ProviderConfig, provider)
        if config is None:
            config = ProviderConfig(
                provider=provider,
                enabled=True,
                base_url=base_url,
                api_key_encrypted=None,
                settings_json=json.dumps({"disabled_models": []}),
            )
            db.add(config)

    db.flush()

    mineru = db.get(ProviderConfig, "mineru")
    paddle = db.get(ProviderConfig, "paddle")
    if mineru and settings.mineru_token and not mineru.api_key_encrypted:
        mineru.api_key_encrypted = encrypt_secret(settings.mineru_token)
    if paddle and settings.paddle_token and not paddle.api_key_encrypted:
        paddle.api_key_encrypted = encrypt_secret(settings.paddle_token)

    user_count = db.scalar(select(func.count(User.id))) or 0
    if user_count == 0 and settings.bootstrap_admin_email and settings.bootstrap_admin_password:
        admin = User(
            email=settings.bootstrap_admin_email.strip().lower(),
            name=settings.bootstrap_admin_name or "站点管理员",
            password_hash=hash_password(settings.bootstrap_admin_password),
            role="admin",
            is_active=True,
        )
        db.add(admin)

    db.commit()
