from __future__ import annotations

import json
import re
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..bootstrap import get_system_setting, provider_models_state
from ..catalog import get_feature, get_model, get_provider
from ..config import get_settings
from ..database import get_db
from ..deps import AuthContext, client_ip, get_auth_context, require_csrf
from ..models import AuditLog, ProviderConfig, RecognitionJob, utcnow
from ..security import iso_dt, sanitize_filename, validate_outbound_url
from ..serializers import job_public
from ..services.docx_export import generate_docx
from ..services.job_runner import get_job_runner
from ..services.result_parser import build_bundle_zip

router = APIRouter(prefix="/api/jobs", tags=["jobs"])
PAGE_RANGE_AGENT_RE = re.compile(r"^\s*\d+\s*(?:-\s*\d+)?\s*$")
PAGE_RANGE_GENERAL_RE = re.compile(r"^[0-9,\-\s]+$")
IMAGE_UPLOAD_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff"}


def _option_default(option: dict[str, Any]) -> Any:
    value = option.get("default")
    return list(value) if isinstance(value, list) else value


def _validate_options(model_def: dict[str, Any], feature: dict[str, Any], raw: dict[str, Any], input_mode: str) -> dict[str, Any]:
    allowed = {item["key"]: item for item in model_def.get("options", [])}
    unknown = set(raw) - set(allowed)
    if unknown:
        raise HTTPException(status_code=400, detail=f"不支持的识别参数：{', '.join(sorted(unknown))}")
    result: dict[str, Any] = {}
    for key, option in allowed.items():
        modes = option.get("modes")
        if modes and input_mode not in modes:
            continue
        value = raw.get(key, _option_default(option))
        kind = option.get("type")
        if kind == "boolean":
            if not isinstance(value, bool):
                raise HTTPException(status_code=400, detail=f"参数 {option['label']} 必须为布尔值")
        elif kind == "select":
            choices = [c["value"] for c in option.get("choices", [])]
            if value not in choices:
                raise HTTPException(status_code=400, detail=f"参数 {option['label']} 取值无效")
        elif kind == "multi_select":
            if not isinstance(value, list):
                raise HTTPException(status_code=400, detail=f"参数 {option['label']} 必须为数组")
            choices = [c["value"] for c in option.get("choices", [])]
            if any(str(v) not in choices for v in value):
                raise HTTPException(status_code=400, detail=f"参数 {option['label']} 包含无效选项")
            value = [str(v) for v in value]
        elif kind == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise HTTPException(status_code=400, detail=f"参数 {option['label']} 必须为数字")
            if option.get("min") is not None and value < option["min"]:
                raise HTTPException(status_code=400, detail=f"参数 {option['label']} 小于允许范围")
            if option.get("max") is not None and value > option["max"]:
                raise HTTPException(status_code=400, detail=f"参数 {option['label']} 超出允许范围")
            if isinstance(option["default"], int) and isinstance(value, float) and value.is_integer():
                value = int(value)
        elif kind == "text":
            if not isinstance(value, str):
                raise HTTPException(status_code=400, detail=f"参数 {option['label']} 必须为文本")
            value = value.strip()
            if len(value) > 500:
                raise HTTPException(status_code=400, detail=f"参数 {option['label']} 过长")
        result[key] = value

    if feature["id"] == "agent" and result.get("pageRange"):
        if not PAGE_RANGE_AGENT_RE.match(result["pageRange"]):
            raise HTTPException(status_code=400, detail="Agent 页码范围仅支持单页或连续范围，例如 5 或 1-10")
    for key in ("pageRanges", "pageRange"):
        if result.get(key) and not PAGE_RANGE_GENERAL_RE.match(result[key]):
            raise HTTPException(status_code=400, detail="页码范围格式无效")
    return result


def _extension(filename: str | None) -> str:
    if not filename:
        return ""
    return Path(filename).suffix.lower().lstrip(".")


def _extract_job_or_404(job_id: str, ctx: AuthContext, db: Session) -> RecognitionJob:
    job = db.get(RecognitionJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job.user_id != ctx.user.id and ctx.user.role != "admin":
        raise HTTPException(status_code=403, detail="无权访问该任务")
    return job


def _job_dir(root: Path, job_id: str) -> Path:
    resolved_root = root.resolve()
    target = (root / job_id).resolve()
    if not target.is_relative_to(resolved_root):
        raise HTTPException(status_code=400, detail="非法的任务目录")
    return target


def _inspect_uploaded_file(target: Path, ext: str, feature_def: dict[str, Any]) -> int | None:
    with target.open("rb") as handle:
        signature = handle.read(8)
    if ext == "pdf" and not signature.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="文件内容不是有效的 PDF")
    if ext == "pdf":
        try:
            reader = PdfReader(str(target))
            if reader.is_encrypted:
                decrypted = False
                try:
                    decrypted = bool(reader.decrypt(""))
                except Exception:
                    decrypted = False
                if not decrypted:
                    raise HTTPException(status_code=400, detail="暂不支持有密码保护的 PDF，请先解除密码后再上传")
            page_count = len(reader.pages)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail="无法读取 PDF 文件，文件可能已损坏") from exc
        if page_count <= 0:
            raise HTTPException(status_code=400, detail="PDF 文件中没有可用页面")
        max_pages = feature_def.get("max_pages")
        if max_pages and page_count > int(max_pages):
            raise HTTPException(status_code=400, detail=f"该识别类型最多支持 {max_pages} 页，当前 PDF 共 {page_count} 页")
        return page_count
    if ext in IMAGE_UPLOAD_EXTENSIONS:
        try:
            with Image.open(target) as image:
                image.verify()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="无法读取图片文件，文件可能已损坏") from exc
        return 1
    return None


def _build_pdf_zip_atomic(result_dir: Path, outputs_dir: Path, output_files: list[dict[str, Any]]) -> Path:
    target = result_dir / "pdf-results.zip"
    if target.is_file() and target.stat().st_size > 0:
        return target
    temp = result_dir / f"pdf-results.{uuid.uuid4().hex}.tmp.zip"
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for item in output_files:
                name = Path(str(item.get("name") or "")).name
                source = (outputs_dir / name).resolve()
                if name and source.is_relative_to(outputs_dir) and source.is_file():
                    archive.write(source, arcname=name)
        temp.replace(target)
        return target
    except Exception:
        temp.unlink(missing_ok=True)
        raise


def _audit(db: Session, user_id: int, action: str, request: Request, job_id: str, detail: dict[str, Any] | None = None) -> None:
    db.add(AuditLog(
        actor_user_id=user_id,
        action=action,
        target_type="job",
        target_id=job_id,
        detail_json=json.dumps(detail or {}, ensure_ascii=False),
        ip_address=client_ip(request),
    ))


@router.get("")
def list_jobs(
    status: str = Query(default="", max_length=30),
    provider: str = Query(default="", max_length=40),
    query: str = Query(default="", max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    filters = [RecognitionJob.user_id == ctx.user.id]
    if status:
        filters.append(RecognitionJob.status == status)
    if provider:
        filters.append(RecognitionJob.provider == provider)
    if query.strip():
        term = f"%{query.strip()}%"
        filters.append(or_(RecognitionJob.original_filename.ilike(term), RecognitionJob.model.ilike(term), RecognitionJob.id.ilike(term)))
    total = db.scalar(select(func.count(RecognitionJob.id)).where(*filters)) or 0
    rows = db.scalars(
        select(RecognitionJob)
        .where(*filters)
        .order_by(RecognitionJob.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {"total": total, "page": page, "pageSize": page_size, "items": [job_public(item) for item in rows]}


@router.post("")
async def create_job(
    request: Request,
    provider: str = Form(...),
    feature: str = Form(...),
    model: str = Form(...),
    input_mode: str = Form(...),
    source_url: str | None = Form(default=None),
    options: str = Form(default="{}"),
    file: UploadFile | None = File(default=None),
    ctx: AuthContext = Depends(require_csrf),
    db: Session = Depends(get_db),
):
    provider_def = get_provider(provider)
    feature_def = get_feature(provider, feature)
    model_def = get_model(provider, feature, model)
    if not provider_def or not feature_def or not model_def:
        raise HTTPException(status_code=400, detail="供应商、识别类型或模型无效")
    if input_mode not in feature_def["input_modes"] or input_mode not in {"upload", "url"}:
        raise HTTPException(status_code=400, detail="输入方式无效")
    config = db.get(ProviderConfig, provider)
    if not config or not config.enabled:
        raise HTTPException(status_code=400, detail="该供应商当前不可用")
    if f"{provider}:{feature}:{model}" in provider_models_state(config)["disabled_models"]:
        raise HTTPException(status_code=400, detail="该模型已由管理员停用")
    if feature_def.get("requires_token") and not config.api_key_encrypted:
        raise HTTPException(status_code=400, detail="该供应商尚未配置鉴权信息，请联系管理员")
    try:
        raw_options = json.loads(options or "{}")
        if not isinstance(raw_options, dict):
            raise ValueError
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="识别参数格式无效") from exc
    validated_options = _validate_options(model_def, feature_def, raw_options, input_mode)

    active_limit = 20 if ctx.user.role == "admin" else 5
    active_count = db.scalar(
        select(func.count(RecognitionJob.id)).where(
            RecognitionJob.user_id == ctx.user.id,
            RecognitionJob.status.in_(["queued", "submitting", "processing"]),
        )
    ) or 0
    if active_count >= active_limit:
        raise HTTPException(status_code=429, detail=f"同时进行的任务已达上限（{active_limit} 个），请等待已有任务完成")

    job_id = uuid.uuid4().hex
    stored_rel: str | None = None
    original_filename: str | None = None
    content_type: str | None = None
    file_size = 0
    page_count: int | None = None
    source_url_value: str | None = None
    created_job_dir: Path | None = None

    if input_mode == "url":
        try:
            source_url_value = validate_outbound_url(source_url or "", allow_private=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        parsed = urlparse(source_url_value)
        url_ext = _extension(parsed.path)
        if model == "MinerU-HTML" and url_ext not in {"html", "htm"}:
            raise HTTPException(status_code=400, detail="HTML 解析模型仅支持 .html / .htm 地址")
        if url_ext and url_ext not in model_def["extensions"]:
            raise HTTPException(status_code=400, detail=f"该模型不支持 .{url_ext} 文件")
    else:
        if not file or not file.filename:
            raise HTTPException(status_code=400, detail="请选择要上传的文件")
        sanitized_upload = sanitize_filename(file.filename, fallback="")
        ext = _extension(sanitized_upload)
        if not ext:
            raw_leaf = re.sub(r"[\x00-\x1f\x7f]+", "", file.filename.replace("\\", "/").rsplit("/", 1)[-1]).strip()
            raw_ext = _extension(raw_leaf)
            if raw_ext:
                ext = raw_ext
                sanitized_upload = ""
        if not ext or ext not in model_def["extensions"]:
            raise HTTPException(status_code=400, detail=f"该模型支持的文件格式：{', '.join(model_def['extensions'])}")
        original_filename = sanitize_filename(sanitized_upload, fallback=f"upload.{ext}")
        content_type = file.content_type
        upload_root = get_settings().upload_dir
        job_dir = _job_dir(upload_root, job_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        created_job_dir = job_dir
        target = job_dir / f"source.{ext}"
        configured_limit = int(get_system_setting(db, "max_upload_mb", str(get_settings().max_upload_mb)))
        max_mb = min(int(feature_def["max_file_mb"]), configured_limit, get_settings().max_upload_mb)
        max_bytes = max_mb * 1024 * 1024
        try:
            with target.open("wb") as handle:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    file_size += len(chunk)
                    if file_size > max_bytes:
                        raise HTTPException(status_code=413, detail=f"文件超过 {max_mb} MB 限制")
                    handle.write(chunk)
            if file_size == 0:
                raise HTTPException(status_code=400, detail="上传文件为空")
            page_count = await run_in_threadpool(_inspect_uploaded_file, target, ext, feature_def)
            stored_rel = f"uploads/{job_id}/source.{ext}"
        except Exception:
            if job_dir.exists():
                shutil.rmtree(job_dir, ignore_errors=True)
            raise
        finally:
            await file.close()

    job = RecognitionJob(
        id=job_id,
        user_id=ctx.user.id,
        task_type="recognition",
        provider=provider,
        feature=feature,
        model=model,
        input_mode=input_mode,
        source_url=source_url_value,
        original_filename=original_filename,
        stored_input_path=stored_rel,
        content_type=content_type,
        file_size=file_size,
        page_count=page_count,
        options_json=json.dumps(validated_options, ensure_ascii=False),
        status="queued",
        progress=0,
        progress_message="已进入队列，等待提交",
    )
    try:
        db.add(job)
        _audit(db, ctx.user.id, "job.create", request, job_id, {"provider": provider, "feature": feature, "model": model, "inputMode": input_mode})
        db.commit()
    except Exception:
        db.rollback()
        if created_job_dir is not None and created_job_dir.exists():
            shutil.rmtree(created_job_dir, ignore_errors=True)
        raise
    try:
        get_job_runner().notify()
    except RuntimeError:
        pass
    return {"job": job_public(job)}


@router.get("/{job_id}/result")
def get_job_result(job_id: str, ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    job = _extract_job_or_404(job_id, ctx, db)
    if job.status != "succeeded":
        raise HTTPException(status_code=409, detail="任务尚未完成")
    path = _job_dir(get_settings().result_dir, job.id) / "normalized.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="结果文件不存在")
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/{job_id}/assets/{asset_path:path}")
def get_job_asset(job_id: str, asset_path: str, ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    job = _extract_job_or_404(job_id, ctx, db)
    assets_root = (_job_dir(get_settings().result_dir, job.id) / "assets").resolve()
    normalized = asset_path.replace("\\", "/").lstrip("/")
    target = (assets_root / normalized).resolve()
    if not target.is_relative_to(assets_root) or not target.is_file():
        raise HTTPException(status_code=404, detail="资源不存在")
    headers = {
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "private, max-age=3600",
    }
    if target.suffix.lower() == ".svg":
        return FileResponse(target, filename=target.name, headers=headers)
    return FileResponse(target, headers=headers)


@router.get("/{job_id}/download")
def download_job_result(
    job_id: str,
    format: str = Query(default="md"),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    job = _extract_job_or_404(job_id, ctx, db)
    if job.status != "succeeded":
        raise HTTPException(status_code=409, detail="任务尚未完成")
    result_dir = _job_dir(get_settings().result_dir, job.id)
    if job.task_type == "pdf" or job.provider == "local":
        summary = json.loads(job.result_summary_json or "{}")
        output_files = summary.get("output_files") or []
        outputs_dir = (result_dir / "outputs").resolve()
        if format == "json":
            target = result_dir / "normalized.json"
            filename = "normalized.json"
        elif format == "zip":
            target = _build_pdf_zip_atomic(result_dir, outputs_dir, output_files)
            filename = "pdf-results.zip"
        elif format.startswith("file-"):
            try:
                index = int(format.split("-", 1)[1])
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="下载项索引无效") from exc
            if index < 0 or index >= len(output_files):
                raise HTTPException(status_code=404, detail="输出文件不存在")
            name = Path(str(output_files[index].get("name") or "")).name
            target = (outputs_dir / name).resolve()
            if not name or not target.is_relative_to(outputs_dir) or not target.is_file():
                raise HTTPException(status_code=404, detail="输出文件不存在")
            filename = name
        else:
            raise HTTPException(status_code=400, detail="不支持的下载格式")
        return FileResponse(target, media_type="application/zip" if filename.endswith(".zip") else ("application/json" if filename.endswith(".json") else "application/pdf"), filename=filename)

    allowed = {"md": ("result.md", "text/markdown; charset=utf-8"), "json": ("normalized.json", "application/json"), "txt": ("plain.txt", "text/plain; charset=utf-8"), "zip": ("bundle.zip", "application/zip"), "docx": ("result.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"), "provider-zip": ("provider-result.zip", "application/zip")}
    if format not in allowed:
        raise HTTPException(status_code=400, detail="不支持的下载格式")
    filename, media_type = allowed[format]
    target = result_dir / filename
    if format == "zip" and not target.exists():
        build_bundle_zip(result_dir)
    if not target.exists():
        raise HTTPException(status_code=404, detail="该任务没有此格式的下载文件")
    base = sanitize_filename(Path(job.original_filename or "").stem, fallback=f"document-{job.id[:8]}")
    suffix = {"md": ".md", "json": ".json", "txt": ".txt", "zip": ".zip", "docx": ".docx", "provider-zip": "-mineru.zip"}[format]
    return FileResponse(target, media_type=media_type, filename=f"{base}{suffix}")


@router.post("/{job_id}/retry")
async def retry_job(job_id: str, request: Request, ctx: AuthContext = Depends(require_csrf), db: Session = Depends(get_db)):
    source_job = _extract_job_or_404(job_id, ctx, db)
    if source_job.task_type != "recognition" or source_job.provider == "local":
        raise HTTPException(status_code=400, detail="仅支持重新提交文档识别任务")
    if source_job.status not in {"failed", "cancelled"}:
        raise HTTPException(status_code=400, detail="只有失败或已取消的任务可以重新提交")

    provider_def = get_provider(source_job.provider)
    feature_def = get_feature(source_job.provider, source_job.feature)
    model_def = get_model(source_job.provider, source_job.feature, source_job.model)
    if not provider_def or not feature_def or not model_def:
        raise HTTPException(status_code=400, detail="原任务的供应商或模型已不可用")
    config = db.get(ProviderConfig, source_job.provider)
    if not config or not config.enabled:
        raise HTTPException(status_code=400, detail="该供应商当前不可用")
    if f"{source_job.provider}:{source_job.feature}:{source_job.model}" in provider_models_state(config)["disabled_models"]:
        raise HTTPException(status_code=400, detail="该模型已由管理员停用")
    if feature_def.get("requires_token") and not config.api_key_encrypted:
        raise HTTPException(status_code=400, detail="该供应商尚未配置鉴权信息，请联系管理员")

    active_limit = 20 if ctx.user.role == "admin" else 5
    active_count = db.scalar(
        select(func.count(RecognitionJob.id)).where(
            RecognitionJob.user_id == ctx.user.id,
            RecognitionJob.status.in_(["queued", "submitting", "processing"]),
        )
    ) or 0
    if active_count >= active_limit:
        raise HTTPException(status_code=429, detail=f"同时进行的任务已达上限（{active_limit} 个），请等待已有任务完成")

    settings = get_settings()
    new_job_id = uuid.uuid4().hex
    stored_rel: str | None = None
    dest_dir: Path | None = None
    if source_job.input_mode == "upload":
        if not source_job.stored_input_path:
            raise HTTPException(status_code=400, detail="原任务的上传文件已不存在，请重新上传")
        src_path = (settings.data_dir / source_job.stored_input_path).resolve()
        if not src_path.is_relative_to(settings.upload_dir.resolve()) or not src_path.is_file():
            raise HTTPException(status_code=400, detail="原任务的上传文件已不存在，请重新上传")
        dest_dir = _job_dir(settings.upload_dir, new_job_id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / src_path.name
        try:
            await run_in_threadpool(shutil.copy2, src_path, dest_path)
        except OSError as exc:
            shutil.rmtree(dest_dir, ignore_errors=True)
            raise HTTPException(status_code=500, detail="复制原文件失败，请重新上传") from exc
        stored_rel = f"uploads/{new_job_id}/{src_path.name}"

    new_job = RecognitionJob(
        id=new_job_id,
        user_id=ctx.user.id,
        task_type="recognition",
        provider=source_job.provider,
        feature=source_job.feature,
        model=source_job.model,
        input_mode=source_job.input_mode,
        source_url=source_job.source_url,
        original_filename=source_job.original_filename,
        stored_input_path=stored_rel,
        content_type=source_job.content_type,
        file_size=source_job.file_size,
        page_count=source_job.page_count,
        options_json=source_job.options_json,
        status="queued",
        progress=0,
        progress_message="已重新加入队列，等待提交",
    )
    try:
        db.add(new_job)
        _audit(db, ctx.user.id, "job.retry", request, new_job_id, {"sourceJobId": source_job.id, "provider": new_job.provider, "model": new_job.model})
        db.commit()
    except Exception:
        db.rollback()
        if dest_dir is not None and dest_dir.exists():
            shutil.rmtree(dest_dir, ignore_errors=True)
        raise
    try:
        get_job_runner().notify()
    except RuntimeError:
        pass
    return {"job": job_public(new_job)}


@router.post("/{job_id}/export-word")
async def export_job_word(job_id: str, request: Request, ctx: AuthContext = Depends(require_csrf), db: Session = Depends(get_db)):
    job = _extract_job_or_404(job_id, ctx, db)
    if job.task_type != "recognition" or job.provider == "local":
        raise HTTPException(status_code=400, detail="仅支持将文档识别结果导出为 Word")
    if job.status != "succeeded":
        raise HTTPException(status_code=409, detail="任务尚未完成")
    result_dir = _job_dir(get_settings().result_dir, job.id)
    docx_target = result_dir / "result.docx"
    summary = json.loads(job.result_summary_json or "{}")
    if not docx_target.is_file():
        md_path = result_dir / "result.md"
        markdown = ""
        if md_path.is_file():
            markdown = md_path.read_text(encoding="utf-8", errors="replace").strip()
        if not markdown:
            norm_path = result_dir / "normalized.json"
            if norm_path.is_file():
                normalized = json.loads(norm_path.read_text(encoding="utf-8"))
                markdown = "\n\n".join(str(p.get("markdown") or "") for p in normalized.get("pages") or []).strip()
        if not markdown:
            raise HTTPException(status_code=400, detail="当前识别结果没有可导出的文本内容")
        title = sanitize_filename(Path(job.original_filename or "").stem, fallback=f"document-{job.id[:8]}")
        await run_in_threadpool(
            generate_docx,
            markdown,
            docx_target,
            assets_dir=result_dir / "assets",
            job_id=job.id,
            title=title,
        )
        await run_in_threadpool(build_bundle_zip, result_dir)
    word_bytes = docx_target.stat().st_size
    word_source = summary.get("word_source") or ("paddle" if job.provider == "paddle" else "local")
    summary.update({"has_word": True, "word_bytes": word_bytes, "word_source": word_source})
    job.result_summary_json = json.dumps(summary, ensure_ascii=False)
    summary_path = result_dir / "summary.json"
    if summary_path.is_file():
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _audit(db, ctx.user.id, "job.export_word", request, job.id, {"wordBytes": word_bytes})
    db.commit()
    return {"job": job_public(job)}


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str, request: Request, ctx: AuthContext = Depends(require_csrf), db: Session = Depends(get_db)):
    job = _extract_job_or_404(job_id, ctx, db)
    if job.status in {"succeeded", "failed", "cancelled"}:
        raise HTTPException(status_code=400, detail="任务已结束，无需取消")
    job.cancel_requested = True
    if job.status == "queued":
        job.status = "cancelled"
        job.progress_message = "已取消"
        job.completed_at = utcnow()
    else:
        job.progress_message = "正在取消，请稍候"
    _audit(db, ctx.user.id, "job.cancel", request, job.id)
    db.commit()
    return {"job": job_public(job)}


@router.delete("/{job_id}")
def delete_job(job_id: str, request: Request, ctx: AuthContext = Depends(require_csrf), db: Session = Depends(get_db)):
    job = _extract_job_or_404(job_id, ctx, db)
    if job.status in {"queued", "submitting", "processing"}:
        raise HTTPException(status_code=409, detail="任务仍在处理中，请先取消后再删除")
    try:
        runner = get_job_runner()
    except RuntimeError:
        runner = None
    if runner is not None and getattr(runner, "is_in_flight", lambda _id: False)(job.id):
        raise HTTPException(status_code=409, detail="任务后台流程尚未完全退出，请稍后再删除")
    upload_target = _job_dir(get_settings().upload_dir, job.id)
    result_target = _job_dir(get_settings().result_dir, job.id)
    _audit(db, ctx.user.id, "job.delete", request, job.id, {"provider": job.provider, "model": job.model})
    db.delete(job)
    db.commit()
    for target in (upload_target, result_target):
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
    return {"ok": True}


@router.get("/{job_id}")
def get_job(job_id: str, ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    job = _extract_job_or_404(job_id, ctx, db)
    return {"job": job_public(job)}
