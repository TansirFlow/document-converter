from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_csv(name: str) -> tuple[str, ...]:
    raw = os.getenv(name, "")
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    app_name: str
    app_env: str
    app_timezone: str
    app_secret_key: str
    data_dir: Path
    database_url: str
    cookie_name: str
    cookie_secure: bool
    session_ttl_hours: int
    max_upload_mb: int
    job_runner_enabled: bool
    job_poll_seconds: float
    max_job_minutes: int
    public_base_url: str
    bootstrap_admin_email: str
    bootstrap_admin_password: str
    bootstrap_admin_name: str
    mineru_token: str
    paddle_token: str
    mineru_base_url: str
    paddle_base_url: str
    allow_private_provider_hosts: bool = False
    audit_log_retention_days: int = 180
    trusted_proxy_ips: tuple[str, ...] = ()

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def result_dir(self) -> Path:
        return self.data_dir / "results"

    @property
    def temp_dir(self) -> Path:
        return self.data_dir / "tmp"

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.upload_dir, self.result_dir, self.temp_dir):
            path.mkdir(parents=True, exist_ok=True)


def build_settings() -> Settings:
    data_dir = Path(os.getenv("DATA_DIR", "./data")).expanduser().resolve()
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    secret = os.getenv("APP_SECRET_KEY", "").strip()
    if not secret:
        if app_env == "production":
            raise RuntimeError("APP_SECRET_KEY is required in production")
        secret = "dev-only-change-me-before-production"
    db_url = os.getenv("DATABASE_URL", "").strip()
    if not db_url:
        db_url = f"sqlite:///{(data_dir / 'app.db').as_posix()}"
    return Settings(
        app_name=os.getenv("APP_NAME", "页流 DocFlow").strip() or "页流 DocFlow",
        app_env=app_env,
        app_timezone=os.getenv("APP_TIMEZONE", "Asia/Shanghai").strip() or "Asia/Shanghai",
        app_secret_key=secret,
        data_dir=data_dir,
        database_url=db_url,
        cookie_name=os.getenv("SESSION_COOKIE_NAME", "docflow_session"),
        cookie_secure=_env_bool("COOKIE_SECURE", app_env == "production"),
        session_ttl_hours=_env_int("SESSION_TTL_HOURS", 168),
        max_upload_mb=_env_int("MAX_UPLOAD_MB", 205),
        job_runner_enabled=_env_bool("JOB_RUNNER_ENABLED", True),
        job_poll_seconds=float(os.getenv("JOB_POLL_SECONDS", "3")),
        max_job_minutes=_env_int("MAX_JOB_MINUTES", 120),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/"),
        bootstrap_admin_email=os.getenv("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower(),
        bootstrap_admin_password=os.getenv("BOOTSTRAP_ADMIN_PASSWORD", ""),
        bootstrap_admin_name=os.getenv("BOOTSTRAP_ADMIN_NAME", "站点管理员").strip() or "站点管理员",
        mineru_token=os.getenv("MINERU_API_TOKEN", "").strip(),
        paddle_token=os.getenv("PADDLEOCR_ACCESS_TOKEN", "").strip(),
        mineru_base_url=os.getenv("MINERU_BASE_URL", "https://mineru.net").rstrip("/"),
        paddle_base_url=os.getenv("PADDLEOCR_BASE_URL", "https://paddleocr.aistudio-app.com").rstrip("/"),
        allow_private_provider_hosts=_env_bool("ALLOW_PRIVATE_PROVIDER_HOSTS", False),
        audit_log_retention_days=max(7, _env_int("AUDIT_LOG_RETENTION_DAYS", 180)),
        trusted_proxy_ips=_env_csv("TRUSTED_PROXY_IPS"),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return build_settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
