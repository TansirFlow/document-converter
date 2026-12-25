from __future__ import annotations

import json
import logging
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..bootstrap import get_system_setting
from ..config import get_settings
from ..database import get_db
from ..deps import AuthContext, client_ip, get_auth_context, require_csrf
from ..models import AuditLog, RecognitionJob, utcnow
from ..security import sanitize_filename
from ..serializers import job_public
from ..services.pdf_preview import PdfPreviewError, render_pdf_page
from ..services.pdf_tools import OPERATIONS, PdfToolError, execute_pdf_operation, inspect_pdf

router = APIRouter(prefix="/api/pdf", tags=["pdf-tools"])
logger = logging.getLogger("docflow.pdf")
MAX_PDF_FILES = 20
MAX_TOTAL_PAGES = 5000
TOTAL_UPLOAD_FACTOR = 2.5
PREVIEW_TTL_HOURS = 24
MAX_PREVIEWS_PER_USER = 12
PREVIEW_WIDTHS = {"thumb": 360, "large": 1500}


def _remove_tree(path: Path) -> None:
    if path.exists() and path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


def _preview_root() -> Path:
    root = (get_settings().temp_dir / "previews").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _preview_dir(preview_id: str) -> Path:
    if len(preview_id) != 32 or any(ch not in "0123456789abcdef" for ch in preview_id):
        raise HTTPException(status_code=404, detail="预览已过期或不存在")
    root = _preview_root()
    target = (root / preview_id).resolve()
    if not target.is_relative_to(root):
        raise HTTPException(status_code=404, detail="预览已过期或不存在")
    return target


def _cleanup_expired_previews() -> None:
    root = _preview_root()
    cutoff = datetime.now().timestamp() - PREVIEW_TTL_HOURS * 3600
    now = utcnow()
    try:
        for item in root.iterdir():
            if not item.is_dir():
                continue
            try:
                if item.stat().st_mtime < cutoff:
                    shutil.rmtree(item, ignore_errors=True)
                    continue
                meta_path = item / "meta.json"
                if meta_path.is_file():
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    expires_raw = str(meta.get("expiresAt") or "")
                    if expires_raw and datetime.fromisoformat(expires_raw) <= now:
                        shutil.rmtree(item, ignore_errors=True)
            except (OSError, ValueError, json.JSONDecodeError):
                pass
    except OSError:
        pass


def _cleanup_and_cap_user_previews(user_id: int) -> None:
    _cleanup_expired_previews()
    root = _preview_root()
    user_dirs: list[tuple[float, Path]] = []
    try:
        for item in root.iterdir():
            if not item.is_dir():
                continue
            meta_path = item / "meta.json"
            if not meta_path.is_file():
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if int(meta.get("userId") or 0) != user_id:
                    continue
                mtime = item.stat().st_mtime
                order_ts = mtime
                created_raw = str(meta.get("createdAt") or "")
                if created_raw:
                    created_dt = datetime.fromisoformat(created_raw)
                    if created_dt.tzinfo is None:
                        created_dt = created_dt.replace(tzinfo=timezone.utc)
                    order_ts = min(mtime, created_dt.timestamp())
                user_dirs.append((order_ts, item))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
    except OSError:
        return
    if len(user_dirs) >= MAX_PREVIEWS_PER_USER:
        user_dirs.sort(key=lambda pair: (pair[0], pair[1].name))
        evict_count = len(user_dirs) - MAX_PREVIEWS_PER_USER + 1
        for _ts, old_dir in user_dirs[:evict_count]:
            shutil.rmtree(old_dir, ignore_errors=True)


async def _save_upload(upload: UploadFile, target: Path, max_bytes: int) -> int:
    size = 0
    with target.open("wb") as handle:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise HTTPException(status_code=413, detail="单个 PDF 文件超过上传大小限制")
            handle.write(chunk)
    if size == 0:
        raise HTTPException(status_code=400, detail=f"文件 {upload.filename or ''} 内容为空")
    with target.open("rb") as handle:
        if not handle.read(5).startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail=f"{upload.filename or '文件'} 不是有效的 PDF")
    return size


def _effective_max_upload_mb(db: Session) -> int:
    settings = get_settings()
    try:
        configured = int(get_system_setting(db, "max_upload_mb", str(settings.max_upload_mb)))
    except ValueError:
        configured = settings.max_upload_mb
    return max(1, min(configured, settings.max_upload_mb))


@router.post("/inspect")
async def inspect_uploaded_pdf(
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    await run_in_threadpool(_cleanup_and_cap_user_previews, ctx.user.id)
    preview_id = uuid.uuid4().hex
    preview_dir = _preview_dir(preview_id)
    source_path = preview_dir / "source.pdf"
    preview_dir.mkdir(parents=True, exist_ok=True)
    try:
        max_bytes = _effective_max_upload_mb(db) * 1024 * 1024
        size = await _save_upload(file, source_path, max_bytes)
        try:
            info = await run_in_threadpool(inspect_pdf, source_path)
        except PdfToolError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if info["pageCount"] > MAX_TOTAL_PAGES:
            raise HTTPException(status_code=400, detail=f"PDF 页数超过 {MAX_TOTAL_PAGES} 页限制")
        filename = sanitize_filename(file.filename, fallback="document.pdf")
        expires_at = utcnow() + timedelta(hours=PREVIEW_TTL_HOURS)
        metadata = {
            "userId": ctx.user.id,
            "filename": filename,
            "pageCount": info["pageCount"],
            "size": size,
            "createdAt": utcnow().isoformat(),
            "expiresAt": expires_at.isoformat(),
        }
        (preview_dir / "meta.json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
        return {
            "previewId": preview_id,
            "previewExpiresAt": expires_at.isoformat() + "Z",
            "filename": filename,
            "size": size,
            **info,
        }
    except Exception:
        _remove_tree(preview_dir)
        raise
    finally:
        await file.close()


@router.get("/previews/{preview_id}/pages/{page_index}")
async def render_preview_page(
    preview_id: str,
    page_index: int,
    size: str = Query(default="thumb"),
    ctx: AuthContext = Depends(get_auth_context),
):
    if size not in PREVIEW_WIDTHS:
        raise HTTPException(status_code=400, detail="预览尺寸无效")
    preview_dir = _preview_dir(preview_id)
    meta_path = preview_dir / "meta.json"
    source_path = preview_dir / "source.pdf"
    if not meta_path.is_file() or not source_path.is_file():
        raise HTTPException(status_code=404, detail="预览已过期或不存在")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=404, detail="预览已过期或不存在") from exc
    if int(meta.get("userId") or 0) != ctx.user.id and ctx.user.role != "admin":
        raise HTTPException(status_code=403, detail="无权访问该预览")
    try:
        expires = datetime.fromisoformat(str(meta.get("expiresAt") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="预览已过期或不存在") from exc
    if expires <= utcnow():
        _remove_tree(preview_dir)
        raise HTTPException(status_code=404, detail="预览已过期，请重新上传文件")
    page_count = int(meta.get("pageCount") or 0)
    if page_index < 0 or page_index >= page_count:
        raise HTTPException(status_code=404, detail="页面不存在")
    cache_path = preview_dir / f"{size}-{page_index:04d}.jpg"
    if not cache_path.is_file():
        try:
            await run_in_threadpool(render_pdf_page, source_path, page_index, cache_path, PREVIEW_WIDTHS[size])
        except PdfPreviewError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FileResponse(cache_path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/jobs")
async def create_pdf_job(
    request: Request,
    operation: str = Form(...),
    options: str = Form(default="{}"),
    files: list[UploadFile] = File(...),
    ctx: AuthContext = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    if operation not in OPERATIONS:
        raise HTTPException(status_code=400, detail="不支持的 PDF 操作")
    if not files:
        raise HTTPException(status_code=400, detail="请选择至少一个 PDF 文件")
    if len(files) > MAX_PDF_FILES:
        raise HTTPException(status_code=400, detail=f"一次最多上传 {MAX_PDF_FILES} 个 PDF 文件")
    if operation == "merge" and len(files) < 2:
        raise HTTPException(status_code=400, detail="合并 PDF 至少需要两个文件")
    if operation != "merge" and len(files) != 1:
        raise HTTPException(status_code=400, detail="该操作一次只能处理一个 PDF 文件")
    try:
        parsed_options = json.loads(options or "{}")
        if not isinstance(parsed_options, dict):
            raise ValueError
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="操作参数格式无效") from exc

    settings = get_settings()
    job_id = uuid.uuid4().hex
    upload_dir = (settings.upload_dir / job_id).resolve()
    result_dir = (settings.result_dir / job_id).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    inputs: list[Path] = []
    input_summary: list[dict] = []
    total_size = 0
    total_pages = 0
    max_single_bytes = _effective_max_upload_mb(db) * 1024 * 1024
    max_total_bytes = int(max_single_bytes * TOTAL_UPLOAD_FACTOR)
    try:
        for index, upload in enumerate(files, start=1):
            filename = sanitize_filename(upload.filename, fallback=f"document-{index}.pdf")
            if not filename.lower().endswith(".pdf"):
                raise HTTPException(status_code=400, detail=f"{filename} 不是 PDF 文件")
            target = upload_dir / f"input-{index:03d}.pdf"
            size = await _save_upload(upload, target, max_single_bytes)
            total_size += size
            if total_size > max_total_bytes:
                raise HTTPException(status_code=413, detail="本次上传的 PDF 总大小超过限制")
            try:
                info = await run_in_threadpool(inspect_pdf, target)
            except PdfToolError as exc:
                raise HTTPException(status_code=400, detail=f"{filename}：{exc}") from exc
            total_pages += int(info["pageCount"])
            if total_pages > MAX_TOTAL_PAGES:
                raise HTTPException(status_code=400, detail=f"单次处理的 PDF 总页数不能超过 {MAX_TOTAL_PAGES} 页")
            inputs.append(target)
            input_summary.append({"name": filename, "size": size, "pageCount": int(info["pageCount"])})
            await upload.close()

        started = utcnow()
        output_dir = result_dir / "outputs"
        try:
            result = await run_in_threadpool(execute_pdf_operation, operation, inputs, output_dir, parsed_options)
        except PdfToolError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        completed = utcnow()

        outputs: list[dict] = []
        artifacts: list[dict] = []
        for output in result["outputs"]:
            resolved = Path(output["path"]).resolve()
            if not resolved.is_relative_to(result_dir) or not resolved.exists():
                raise RuntimeError("PDF output path escaped result directory")
            item = {
                "name": output["name"],
                "path": f"outputs/{output['name']}",
                "size": int(output["size"]),
                "pageCount": int(output["pageCount"]),
            }
            outputs.append(item)
            artifacts.append({
                "label": output["name"],
                "path": item["path"],
                "url": "",
                "type": "pdf",
                "size": item["size"],
                "pageCount": item["pageCount"],
            })
        normalized = {
            "version": 1,
            "provider": "local",
            "feature": operation,
            "model": "pypdf",
            "pages": [],
            "artifacts": artifacts,
            "meta": {
                "result_kind": "pdf",
                "operation": operation,
                "summary": result.get("summary") or {},
                "outputFiles": outputs,
                "inputs": input_summary,
            },
        }
        (result_dir / "normalized.json").write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")

        if len(outputs) == 1:
            display_name = outputs[0]["name"]
        else:
            display_name = f"{operation}-{len(outputs)}files.zip"
        summary = {
            "result_kind": "pdf",
            "operation": operation,
            "page_count": int(result.get("pageCount") or 0),
            "output_count": len(outputs),
            "output_files": outputs,
            "source_files": input_summary,
            "details": result.get("summary") or {},
        }
        duration_ms = max(0, int((completed - started).total_seconds() * 1000))
        job = RecognitionJob(
            id=job_id,
            user_id=ctx.user.id,
            task_type="pdf",
            provider="local",
            feature=operation,
            model="pypdf",
            input_mode="upload",
            original_filename=display_name,
            stored_input_path=f"uploads/{job_id}",
            content_type="application/pdf",
            file_size=total_size,
            page_count=int(result.get("pageCount") or 0),
            options_json=json.dumps(parsed_options, ensure_ascii=False),
            status="succeeded",
            progress=100,
            progress_message="PDF 处理完成",
            provider_meta_json=json.dumps({"files": input_summary}, ensure_ascii=False),
            result_summary_json=json.dumps(summary, ensure_ascii=False),
            created_at=started,
            submitted_at=started,
            completed_at=completed,
            duration_ms=duration_ms,
            updated_at=completed,
        )
        db.add(job)
        db.add(AuditLog(
            actor_user_id=ctx.user.id,
            action="job.pdf.create",
            target_type="job",
            target_id=job_id,
            detail_json=json.dumps({"operation": operation, "inputCount": len(inputs), "outputCount": len(outputs)}, ensure_ascii=False),
            ip_address=client_ip(request),
        ))
        db.commit()
        return {"job": job_public(job)}
    except HTTPException:
        _remove_tree(upload_dir)
        _remove_tree(result_dir)
        raise
    except Exception:
        logger.exception("PDF operation failed")
        _remove_tree(upload_dir)
        _remove_tree(result_dir)
        raise HTTPException(status_code=500, detail="PDF 处理失败，请稍后重试")
    finally:
        for upload in files:
            try:
                await upload.close()
            except Exception:
                pass
