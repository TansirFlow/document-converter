from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_settings = get_settings()
_settings.ensure_dirs()
engine = create_engine(
    _settings.database_url,
    connect_args={"check_same_thread": False, "timeout": 15} if _settings.database_url.startswith("sqlite") else {},
    pool_pre_ping=True,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, _connection_record):
    if _settings.database_url.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_database() -> None:
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_jobs_user_created ON recognition_jobs (user_id, created_at)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_jobs_user_status ON recognition_jobs (user_id, status)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_jobs_provider_status_created ON recognition_jobs (provider, status, created_at)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_sessions_user_expires ON auth_sessions (user_id, expires_at)"))
