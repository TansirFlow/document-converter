from __future__ import annotations

import asyncio
import html
import json
import logging
import mimetypes
import posixpath
import re
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse

import httpx
from sqlalchemy.orm import Session

from ..models import RecognitionJob
from .docx_export import generate_docx
from .providers.base import PollResult

logger = logging.getLogger("docflow.results")
MAX_RESULT_BYTES = 600 * 1024 * 1024
MAX_ZIP_FILES = 6000
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".bmp"}


class ResultProcessingError(Exception):
    pass


def _safe_name(name: str, fallback: str = "file") -> str:
    name = Path(name).name.strip()
    cleaned = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "_", name)
    return cleaned[:160] or fallback


def _job_dir(root: Path, job_id: str) -> Path:
    target = (root / job_id).resolve()
    base = root.resolve()
    if not target.is_relative_to(base):
        raise ResultProcessingError("非法的任务目录")
    return target


def _asset_url(job_id: str, relative_path: str) -> str:
    return f"/api/jobs/{job_id}/assets/{quote(relative_path, safe='/')}"


def _json_write(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _strip_markdown(markdown: str) -> str:
    text = re.sub(r"```.*?```", "", markdown, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"^[#>*\-\s]+", "", text, flags=re.M)
    text = html.unescape(text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def rewrite_markdown_assets(markdown: str, mapping: dict[str, str]) -> str:
    normalized = {unquote(k).lstrip("./"): v for k, v in mapping.items()}

    def replacement(match: re.Match[str]) -> str:
        prefix, raw_url, suffix = match.group(1), match.group(2), match.group(3)
        key = unquote(raw_url.strip("<>")).lstrip("./")
        key = posixpath.normpath(key).replace("\\", "/")
        return f"{prefix}{normalized.get(key, raw_url)}{suffix}"

    markdown = re.sub(r"(!\[[^\]]*\]\()([^\s)]+)(\))", replacement, markdown)
    def html_img(match: re.Match[str]) -> str:
        key = unquote(match.group(2)).lstrip("./")
        key = posixpath.normpath(key).replace("\\", "/")
        return f'{match.group(1)}"{normalized.get(key, match.group(2))}"'
    return re.sub(r'(<img[^>]+src=)"([^"]+)"', html_img, markdown, flags=re.I)


async def download_file(client: httpx.AsyncClient, url: str, destination: Path, limit: int = MAX_RESULT_BYTES) -> int:
    destination.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    try:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            with destination.open("wb") as handle:
                async for chunk in response.aiter_bytes(1024 * 128):
                    total += len(chunk)
                    if total > limit:
                        raise ResultProcessingError("供应商结果文件超过允许大小")
                    handle.write(chunk)
    except httpx.HTTPError as exc:
        raise ResultProcessingError("从供应商下载结果失败") from exc
    return total


async def download_text(client: httpx.AsyncClient, url: str, limit: int = 50 * 1024 * 1024) -> str:
    chunks: list[bytes] = []
    total = 0
    try:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes(1024 * 64):
                total += len(chunk)
                if total > limit:
                    raise ResultProcessingError("供应商 Markdown 结果超过允许大小")
                chunks.append(chunk)
        return b"".join(chunks).decode("utf-8", errors="replace")
    except httpx.HTTPError as exc:
        raise ResultProcessingError("下载供应商 Markdown 结果失败") from exc


def _safe_extract_zip(zip_path: Path, destination: Path) -> list[str]:
    destination.mkdir(parents=True, exist_ok=True)
    total_size = 0
    file_count = 0
    extracted: list[str] = []
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                file_count += 1
                if file_count > MAX_ZIP_FILES:
                    raise ResultProcessingError("结果压缩包文件数量超出限制")
                total_size += info.file_size
                if total_size > MAX_RESULT_BYTES:
                    raise ResultProcessingError("结果压缩包解压后超过允许大小")
                name = info.filename.replace("\\", "/")
                if name.startswith("/") or ".." in Path(name).parts:
                    continue
                target = (destination / name).resolve()
                if not target.is_relative_to(destination.resolve()):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
                extracted.append(name)
    except zipfile.BadZipFile as exc:
        raise ResultProcessingError("MinerU 返回的结果压缩包已损坏") from exc
    return extracted


def _extension_from_url(url: str, default: str = ".jpg") -> str:
    ext = Path(urlparse(url).path).suffix.lower()
    return ext if ext in IMAGE_EXTENSIONS else default


def _parse_provider_payload(raw: str) -> list[dict[str, Any]]:
    stripped = raw.strip()
    if not stripped:
        raise ResultProcessingError("供应商返回了空的识别结果")
    try:
        value = json.loads(stripped)
        if isinstance(value, list):
            return [x for x in value if isinstance(x, dict)]
        if isinstance(value, dict):
            return [value]
    except json.JSONDecodeError:
        pass
    rows: list[dict[str, Any]] = []
    for line in stripped.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
            if isinstance(item, dict):
                rows.append(item)
        except json.JSONDecodeError:
            continue
    if not rows:
        raise ResultProcessingError("无法解析供应商返回的结果文件")
    return rows


async def _finalize_mineru_zip(job: RecognitionJob, result_url: str, result_dir: Path, client: httpx.AsyncClient) -> dict[str, Any]:
    zip_path = result_dir / "provider-result.zip"
    await download_file(client, result_url, zip_path, limit=MAX_RESULT_BYTES)
    source_dir = result_dir / "source"
    entries = await asyncio.to_thread(_safe_extract_zip, zip_path, source_dir)

    assets_dir = result_dir / "assets" / "mineru"
    mapping: dict[str, str] = {}
    artifacts: list[dict[str, str]] = []
    for name in entries:
        suffix = Path(name).suffix.lower()
        if suffix not in IMAGE_EXTENSIONS:
            continue
        rel = posixpath.normpath(name).lstrip("/")
        if rel.startswith("../"):
            continue
        target = (assets_dir / rel).resolve()
        if not target.is_relative_to(assets_dir.resolve()):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_dir / rel, target)
        asset_rel = f"mineru/{rel}"
        mapping[rel] = _asset_url(job.id, asset_rel)
        artifacts.append({"label": Path(rel).name, "path": asset_rel, "url": mapping[rel], "type": "image"})

    markdown_candidates = sorted(source_dir.rglob("*.md"), key=lambda p: (p.name.lower() != "full.md", len(p.as_posix())))
    if not markdown_candidates:
        raise ResultProcessingError("MinerU 结果中未找到 Markdown 文件")
    source_md = markdown_candidates[0]
    markdown = source_md.read_text(encoding="utf-8", errors="replace")
    markdown = rewrite_markdown_assets(markdown, mapping)
    plain = _strip_markdown(markdown)
    meta: dict[str, Any] = {"result_kind": "zip", "provider_zip": True}
    docx_candidates = sorted(source_dir.rglob("*.docx"), key=lambda item: (item.name.lower() != "full.docx", len(item.as_posix())))
    if docx_candidates:
        docx_target = result_dir / "result.docx"
        shutil.copy2(docx_candidates[0], docx_target)
        meta.update({
            "has_word": True,
            "word_source": "mineru",
            "word_bytes": docx_target.stat().st_size,
        })
    normalized = {
        "version": 1,
        "provider": "mineru",
        "feature": job.feature,
        "model": job.model,
        "pages": [{"index": 1, "markdown": markdown, "plain_text": plain}],
        "artifacts": artifacts,
        "source_files": entries,
        "meta": meta,
    }
    _json_write(result_dir / "normalized.json", normalized)
    (result_dir / "result.md").write_text(markdown, encoding="utf-8")
    (result_dir / "plain.txt").write_text(plain, encoding="utf-8")
    return normalized


async def _finalize_markdown(job: RecognitionJob, result_url: str, result_dir: Path, client: httpx.AsyncClient) -> dict[str, Any]:
    markdown = await download_text(client, result_url)
    plain = _strip_markdown(markdown)
    (result_dir / "provider-result.md").write_text(markdown, encoding="utf-8")
    (result_dir / "result.md").write_text(markdown, encoding="utf-8")
    (result_dir / "plain.txt").write_text(plain, encoding="utf-8")
    normalized = {
        "version": 1,
        "provider": job.provider,
        "feature": job.feature,
        "model": job.model,
        "pages": [{"index": 1, "markdown": markdown, "plain_text": plain}],
        "artifacts": [],
        "meta": {"result_kind": "markdown"},
    }
    _json_write(result_dir / "normalized.json", normalized)
    return normalized


async def _download_paddle_image(
    client: httpx.AsyncClient,
    url: str,
    target: Path,
    semaphore: asyncio.Semaphore,
) -> bool:
    async with semaphore:
        try:
            await download_file(client, url, target, limit=80 * 1024 * 1024)
            return True
        except ResultProcessingError:
            return False


async def _finalize_paddle(job: RecognitionJob, result_url: str, result_dir: Path, client: httpx.AsyncClient) -> dict[str, Any]:
    raw_path = result_dir / "provider-result.json"
    await download_file(client, result_url, raw_path, limit=300 * 1024 * 1024)
    rows = _parse_provider_payload(raw_path.read_text(encoding="utf-8", errors="replace"))
    pages: list[dict[str, Any]] = []
    artifacts: list[dict[str, str]] = []
    semaphore = asyncio.Semaphore(5)
    tasks: list[tuple[asyncio.Task[bool], dict[str, str]]] = []

    page_number = 0
    is_ocr = job.feature == "ocr"
    for row in rows:
        result = row.get("result") if isinstance(row.get("result"), dict) else row
        if not isinstance(result, dict):
            continue
        if is_ocr:
            for item in result.get("ocrResults") or []:
                page_number += 1
                pruned = item.get("prunedResult") if isinstance(item.get("prunedResult"), dict) else {}
                texts = [str(x) for x in (pruned.get("rec_texts") or []) if str(x).strip()]
                scores = [float(x) for x in (pruned.get("rec_scores") or []) if isinstance(x, (int, float))]
                markdown = "\n\n".join(texts)
                page_artifacts: list[dict[str, str]] = []
                for key, label in (("ocrImage", "OCR 可视化"), ("inputImage", "输入预览")):
                    url = item.get(key)
                    if not isinstance(url, str) or not url.startswith("http"):
                        continue
                    ext = _extension_from_url(url)
                    asset_rel = f"paddle/page-{page_number:03d}/{key}{ext}"
                    target = result_dir / "assets" / asset_rel
                    task = asyncio.create_task(_download_paddle_image(client, url, target, semaphore))
                    artifact = {"label": f"第 {page_number} 页 · {label}", "path": asset_rel, "url": _asset_url(job.id, asset_rel), "type": "image", "page": page_number}
                    tasks.append((task, artifact))
                pages.append({
                    "index": page_number,
                    "markdown": markdown,
                    "plain_text": markdown,
                    "text_count": len(texts),
                    "average_score": round(sum(scores) / len(scores), 5) if scores else None,
                    "artifacts": page_artifacts,
                })
        else:
            for item in result.get("layoutParsingResults") or []:
                page_number += 1
                markdown_info = item.get("markdown") if isinstance(item.get("markdown"), dict) else {}
                markdown = str(markdown_info.get("text") or "")
                image_map = markdown_info.get("images") if isinstance(markdown_info.get("images"), dict) else {}
                mapping: dict[str, str] = {}
                for raw_name, url in image_map.items():
                    if not isinstance(url, str) or not url.startswith("http"):
                        continue
                    rel = posixpath.normpath(str(raw_name)).lstrip("/")
                    if rel.startswith("../"):
                        continue
                    if Path(rel).suffix.lower() not in IMAGE_EXTENSIONS:
                        rel = f"{rel}.jpg"
                    asset_rel = f"paddle/page-{page_number:03d}/images/{rel}"
                    target = result_dir / "assets" / asset_rel
                    mapping[str(raw_name)] = _asset_url(job.id, asset_rel)
                    task = asyncio.create_task(_download_paddle_image(client, url, target, semaphore))
                    artifact = {"label": f"第 {page_number} 页 · {Path(rel).name}", "path": asset_rel, "url": _asset_url(job.id, asset_rel), "type": "image", "page": page_number}
                    tasks.append((task, artifact))
                markdown = rewrite_markdown_assets(markdown, mapping)
                output_images = item.get("outputImages") if isinstance(item.get("outputImages"), dict) else {}
                for name, url in output_images.items():
                    if not isinstance(url, str) or not url.startswith("http"):
                        continue
                    ext = _extension_from_url(url)
                    asset_rel = f"paddle/page-{page_number:03d}/output/{_safe_name(str(name), 'visual')}{ext}"
                    target = result_dir / "assets" / asset_rel
                    task = asyncio.create_task(_download_paddle_image(client, url, target, semaphore))
                    artifact = {"label": f"第 {page_number} 页 · {str(name)}", "path": asset_rel, "url": _asset_url(job.id, asset_rel), "type": "image", "page": page_number}
                    tasks.append((task, artifact))
                pages.append({"index": page_number, "markdown": markdown, "plain_text": _strip_markdown(markdown), "artifacts": []})

    if not pages:
        raise ResultProcessingError("PaddleOCR 结果中没有可展示的页面")

    if tasks:
        results = await asyncio.gather(*(task for task, _ in tasks), return_exceptions=True)
        by_page: dict[int, list[dict[str, str]]] = {}
        for (task, artifact), outcome in zip(tasks, results, strict=False):
            if outcome is True:
                artifacts.append(artifact)
                by_page.setdefault(int(artifact["page"]), []).append(artifact)
        for page in pages:
            page["artifacts"] = by_page.get(int(page["index"]), [])

    combined = "\n\n".join(page["markdown"] for page in pages if page["markdown"]).strip()
    plain = "\n\n".join(page["plain_text"] for page in pages if page["plain_text"]).strip()
    (result_dir / "result.md").write_text(combined, encoding="utf-8")
    (result_dir / "plain.txt").write_text(plain, encoding="utf-8")
    meta: dict[str, Any] = {"result_kind": "paddle_ocr" if is_ocr else "paddle_doc", "row_count": len(rows)}
    try:
        job_options = json.loads(job.options_json or "{}")
    except json.JSONDecodeError:
        job_options = {}
    if job_options.get("exportWord") and combined:
        try:
            docx_target = result_dir / "result.docx"
            await asyncio.to_thread(
                generate_docx,
                combined,
                docx_target,
                assets_dir=result_dir / "assets",
                job_id=job.id,
                title=Path(job.original_filename or "document").stem,
            )
            meta.update({
                "has_word": True,
                "word_source": "paddle",
                "word_bytes": docx_target.stat().st_size,
            })
        except Exception as exc:
            logger.warning("Paddle DOCX export failed for job %s: %s", job.id, exc)
    normalized = {
        "version": 1,
        "provider": "paddle",
        "feature": job.feature,
        "model": job.model,
        "pages": pages,
        "artifacts": artifacts,
        "meta": meta,
    }
    _json_write(result_dir / "normalized.json", normalized)
    return normalized


def build_bundle_zip(result_dir: Path) -> Path:
    bundle = result_dir / "bundle.zip"
    temp = result_dir / f"bundle.{uuid.uuid4().hex}.tmp.zip"
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path in sorted(result_dir.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(result_dir).as_posix()
                if (
                    rel in {"bundle.zip", "provider-result.zip"}
                    or rel.startswith("source/")
                    or ".tmp." in path.name
                ):
                    continue
                archive.write(path, arcname=rel)
        temp.replace(bundle)
        return bundle
    except Exception:
        temp.unlink(missing_ok=True)
        raise


async def finalize_job_result(job: RecognitionJob, poll: PollResult, root_dir: Path) -> dict[str, Any]:
    result_dir = _job_dir(root_dir, job.id)
    result_dir.mkdir(parents=True, exist_ok=True)
    timeout = httpx.Timeout(connect=20.0, read=180.0, write=60.0, pool=30.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, trust_env=False) as client:
        if poll.result_kind == "zip":
            normalized = await _finalize_mineru_zip(job, poll.result_url or "", result_dir, client)
        elif poll.result_kind == "markdown":
            normalized = await _finalize_markdown(job, poll.result_url or "", result_dir, client)
        elif poll.result_kind in {"paddle_ocr", "paddle_doc"}:
            normalized = await _finalize_paddle(job, poll.result_url or "", result_dir, client)
        else:
            raise ResultProcessingError("不支持的供应商结果类型")
    await asyncio.to_thread(build_bundle_zip, result_dir)
    result_meta = normalized.get("meta") or {}
    word_path = result_dir / "result.docx"
    summary = {
        "page_count": len(normalized.get("pages") or []) or job.page_count or 0,
        "artifact_count": len(normalized.get("artifacts") or []),
        "result_kind": result_meta.get("result_kind", poll.result_kind),
        "preview_characters": len(normalized.get("pages", [{}])[0].get("plain_text", "")) if normalized.get("pages") else 0,
        "has_preview": True,
        "has_word": word_path.is_file(),
    }
    if word_path.is_file():
        summary["word_bytes"] = word_path.stat().st_size
        summary["word_source"] = result_meta.get("word_source") or ("mineru" if job.provider == "mineru" else "paddle")
    _json_write(result_dir / "summary.json", summary)
    return summary
