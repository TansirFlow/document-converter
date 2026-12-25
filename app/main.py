from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .bootstrap import bootstrap_database, get_system_setting
from .config import get_settings
from .database import SessionLocal, init_database
from .routers import account, admin, auth, catalog, jobs, pdf
from .services.job_runner import get_job_runner

logger = logging.getLogger("docflow")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_database()
    db = SessionLocal()
    try:
        bootstrap_database(db)
    finally:
        db.close()
    runner = get_job_runner()
    await runner.start()
    try:
        yield
    finally:
        await runner.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="DocFlow API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/api/docs" if settings.app_env != "production" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.app_env != "production" else None,
    )
    app.add_middleware(GZipMiddleware, minimum_size=800)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if settings.cookie_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        path = request.url.path
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        else:
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'",
            )
            if response.status_code == 200 and path.startswith("/assets/"):
                response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
            elif response.status_code == 200 and (path.startswith("/brands/") or path == "/favicon.svg"):
                response.headers.setdefault("Cache-Control", "public, max-age=86400")
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException):
        message = exc.detail if isinstance(exc.detail, str) else "请求失败"
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "message": message})

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, _exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"ok": False, "message": "提交的数据格式不正确，请检查后重试"})

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        logger.exception("unhandled application error: %s", exc)
        return JSONResponse(status_code=500, content={"ok": False, "message": "服务器内部错误，请稍后重试"})

    @app.get("/api/health")
    def health():
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
        except Exception:
            logger.exception("health check database probe failed")
            return JSONResponse(status_code=503, content={"ok": False, "service": "docflow", "status": "unhealthy"})
        finally:
            db.close()
        return {"ok": True, "service": "docflow", "status": "healthy"}

    @app.get("/api/site")
    def site_info():
        db = SessionLocal()
        try:
            return {
                "siteName": get_system_setting(db, "site_name", settings.app_name),
                "tagline": get_system_setting(db, "site_tagline", "让每一页文档，都变成可用的数据。"),
                "allowRegistration": get_system_setting(db, "allow_registration", "true").lower() == "true",
                "providers": [
                    {"id": "mineru", "name": "MinerU", "description": "复杂 PDF 与多模态文档精准解析"},
                    {"id": "paddle", "name": "PaddleOCR", "description": "多模型 OCR 与 PaddleOCR-VL 文档解析"},
                ],
            }
        finally:
            db.close()

    app.include_router(auth.router)
    app.include_router(account.router)
    app.include_router(catalog.router)
    app.include_router(jobs.router)
    app.include_router(pdf.router)
    app.include_router(admin.router)

    dist = Path(os.getenv("FRONTEND_DIST", str(Path(__file__).resolve().parent.parent / "frontend" / "dist")))
    if dist.exists() and (dist / "index.html").exists():
        assets = dist / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa_fallback(full_path: str):
            if full_path.startswith("api/") or full_path == "api":
                return JSONResponse(status_code=404, content={"ok": False, "message": "接口不存在"})
            candidate = (dist / full_path).resolve()
            if candidate.is_relative_to(dist.resolve()) and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
