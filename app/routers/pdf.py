from __future__ import annotations

import json
import logging
import shutil
import uuid
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..database import get_db
from ..deps import AuthContext, client_ip, get_auth_context, require_csrf
from ..models import AuditLog, RecognitionJob, utcnow
from ..serializers import job_public
from ..services.pdf_tools import OPERATIONS, PdfToolError, execute_pdf_operation, inspect_pdf

router = APIRouter(prefix="/api/pdf", tags=["pdf-tools"])
logger = logging.getLogger("docflow.pdf")
MAX_PDF_FILES = 20
MAX_TOTAL_PAGES = 5000
TOTAL_UPLOAD_FACTOR = 2.5


def _remove_tree(path: Path) -> None:
    if path.exists() and path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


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


@router.post("/inspect")
async def inspect_uploaded_pdf(file: UploadFile = File(...), _ctx: AuthContext = Depends(get_auth_context)):
    settings = get_settings()
    temp_path = settings.temp_dir / f"inspect-{uuid.uuid4().hex}.pdf"
    try:
        max_bytes = settings.max_upload_mb * 1024 * 1024
        await _save_upload(file, temp_path, max_bytes)
        try:
            info = await run_in_threadpool(inspect_pdf, temp_path)
        except PdfToolError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if info["pageCount"] > MAX_TOTAL_PAGES:
            raise HTTPException(status_code=400, detail=f"PDF 页数超过 {MAX_TOTAL_PAGES} 页限制")
        return {
            "filename": Path(file.filename or "document.pdf").name,
            "size": temp_path.stat().st_size,
            **info,
        }
    finally:
        await file.close()
        temp_path.unlink(missing_ok=True)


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
    max_single_bytes = settings.max_upload_mb * 1024 * 1024
    max_total_bytes = int(max_single_bytes * TOTAL_UPLOAD_FACTOR)
    try:
        for index, upload in enumerate(files, start=1):
            filename = Path(upload.filename or f"document-{index}.pdf").name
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
