from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import RecognitionJob, User
from .security import iso_dt


def _loads(value: str | None) -> dict[str, Any]:
    try:
        data = json.loads(value or "{}")
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def user_public(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "isAdmin": user.role == "admin",
        "isActive": user.is_active,
        "createdAt": iso_dt(user.created_at),
        "lastLoginAt": iso_dt(user.last_login_at),
    }


def job_public(job: RecognitionJob, *, include_user: bool = False) -> dict[str, Any]:
    summary = _loads(job.result_summary_json)
    data = {
        "id": job.id,
        "taskType": job.task_type,
        "provider": job.provider,
        "feature": job.feature,
        "model": job.model,
        "inputMode": job.input_mode,
        "originalFilename": job.original_filename,
        "sourceUrl": job.source_url,
        "fileSize": job.file_size,
        "pageCount": summary.get("page_count") or job.page_count,
        "status": job.status,
        "progress": job.progress,
        "progressMessage": job.progress_message,
        "errorMessage": job.error_message,
        "cancelRequested": job.cancel_requested,
        "createdAt": iso_dt(job.created_at),
        "submittedAt": iso_dt(job.submitted_at),
        "completedAt": iso_dt(job.completed_at),
        "durationMs": job.duration_ms,
        "resultSummary": summary,
        "isActive": job.status in {"queued", "submitting", "processing"},
        "downloads": _download_options(job),
    }
    if include_user and job.user is not None:
        data["user"] = {"id": job.user.id, "email": job.user.email, "name": job.user.name}
    return data


def _download_options(job: RecognitionJob) -> list[dict[str, Any]]:
    if job.status != "succeeded":
        return []
    if job.task_type == "pdf" or job.provider == "local":
        summary = _loads(job.result_summary_json)
        output_files = summary.get("output_files") or []
        options: list[dict[str, Any]] = []
        if len(output_files) > 1:
            options.append({"format": "zip", "label": "全部结果打包 ZIP", "filename": "pdf-results.zip"})
        for index, item in enumerate(output_files):
            name = str(item.get("name") or f"output-{index + 1}.pdf")
            options.append({
                "format": f"file-{index}",
                "label": name,
                "filename": name,
                "size": int(item.get("size") or 0),
                "pageCount": int(item.get("pageCount") or 0),
            })
        if not options:
            options.append({"format": "json", "label": "处理结果 JSON", "filename": "normalized.json"})
        return options
    options = [
        {"format": "md", "label": "Markdown"},
        {"format": "json", "label": "结构化 JSON"},
        {"format": "txt", "label": "纯文本"},
        {"format": "zip", "label": "结果打包"},
    ]
    summary = _loads(job.result_summary_json)
    if summary.get("has_word"):
        word_label = (
            "Word 文档（本站生成）"
            if summary.get("word_source") == "paddle"
            else "Word 文档 (.docx)"
        )
        options.insert(0, {
            "format": "docx",
            "label": word_label,
            "filename": f"{Path(job.original_filename or 'document').stem}.docx",
            "size": int(summary.get("word_bytes") or 0),
        })
    if job.provider == "mineru" and job.feature == "precise":
        options.append({"format": "provider-zip", "label": "MinerU 原始 ZIP"})
    return options
