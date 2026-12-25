from __future__ import annotations

import asyncio
import html
import ipaddress
import json
import logging
import mimetypes
import posixpath
import re
import shutil
import stat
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


MD_IMAGE_ASSET_RE = re.compile(
    r'(!\[[^\]]*\]\(\s*)(<[^>\n]+>|[^\s)<>]+)(\s*(?:"[^"\n]*"|\'[^\'\n]*\'|\([^)\n]*\))?\s*\))'
)
HTML_IMG_SRC_RE = re.compile(r"""(<img\b[^>]*?\s+src\s*=\s*)(["'])([^"']+)\2""", re.I)


def _norm_asset_key(raw: str) -> str:
    return posixpath.normpath(unquote(raw.strip().strip("<>")).replace("\\", "/")).lstrip("/")


def _is_safe_remote_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname or hostname in {"localhost", "localhost.localdomain"}:
        return False
    ip_candidate = hostname.split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(ip_candidate)
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    return True


def _detect_mineru_page_count(source_dir: Path, poll_raw: dict[str, Any] | None, fallback: int | None) -> int:
    if isinstance(poll_raw, dict):
        progress = poll_raw.get("extract_progress")
        if isinstance(progress, dict):
            total_pages = progress.get("total_pages")
            if isinstance(total_pages, int) and not isinstance(total_pages, bool) and total_pages > 0:
                return total_pages
            if isinstance(total_pages, str) and total_pages.isdigit() and int(total_pages) > 0:
                return int(total_pages)
    for content_list_path in sorted(source_dir.rglob("*_content_list.json")):
        try:
            items = json.loads(content_list_path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(items, list):
            page_indices = [
                int(x["page_idx"])
                for x in items
                if isinstance(x, dict)
                and isinstance(x.get("page_idx"), int)
                and not isinstance(x.get("page_idx"), bool)
                and x["page_idx"] >= 0
            ]
            if page_indices:
                return max(page_indices) + 1
    if isinstance(fallback, int) and not isinstance(fallback, bool) and fallback > 0:
        return fallback
    return 1


def _strip_markdown(markdown: str) -> str:
    text = markdown.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"^[ \t]*(?:```|~~~)[^\n]*$", "", text, flags=re.M)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<br\s*/?>|</(?:tr|p|div)\s*>", "\n", text, flags=re.I)
    text = re.sub(r"</t[dh]\s*>", "\t", text, flags=re.I)
    text = re.sub(r"</?[A-Za-z][^>\n]*>", "", text)
    text = re.sub(r"^[ \t]*(?:#{1,6}[ \t]+|>[ \t]?|[-*+][ \t]+)", "", text, flags=re.M)
    text = html.unescape(text)
    text = "\n".join(line.rstrip(" \t") for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def rewrite_markdown_assets(markdown: str, mapping: dict[str, str]) -> str:
    if not mapping:
        return markdown
    normalized = {_norm_asset_key(k): v for k, v in mapping.items()}

    def replacement(match: re.Match[str]) -> str:
        prefix, raw_url, suffix = match.group(1), match.group(2), match.group(3)
        key = _norm_asset_key(raw_url)
        return f"{prefix}{normalized.get(key, raw_url)}{suffix}"

    markdown = MD_IMAGE_ASSET_RE.sub(replacement, markdown)

    def html_img(match: re.Match[str]) -> str:
        prefix, quote_char, raw_src = match.group(1), match.group(2), match.group(3)
        key = _norm_asset_key(raw_src)
        return f"{prefix}{quote_char}{normalized.get(key, raw_src)}{quote_char}"

    return HTML_IMG_SRC_RE.sub(html_img, markdown)


async def download_file(client: httpx.AsyncClient, url: str, destination: Path, limit: int = MAX_RESULT_BYTES) -> int:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(f"{destination.name}.{uuid.uuid4().hex}.tmp")
    total = 0
    try:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            with temp.open("wb") as handle:
                async for chunk in response.aiter_bytes(1024 * 128):
                    total += len(chunk)
                    if total > limit:
                        raise ResultProcessingError("供应商结果文件超过允许大小")
                    handle.write(chunk)
        temp.replace(destination)
    except httpx.HTTPError as exc:
        temp.unlink(missing_ok=True)
        raise ResultProcessingError("从供应商下载结果失败") from exc
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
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
    dest_root = destination.resolve()
    total_size = 0
    file_count = 0
    extracted: list[str] = []
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                if stat.S_ISLNK(info.external_attr >> 16):
                    continue
                file_count += 1
                if file_count > MAX_ZIP_FILES:
                    raise ResultProcessingError("结果压缩包文件数量超出限制")
                name = info.filename.replace("\\", "/")
                if name.startswith("/") or ".." in Path(name).parts:
                    continue
                target = (destination / name).resolve()
                if not target.is_relative_to(dest_root):
                    continue
                if total_size + max(0, info.file_size) > MAX_RESULT_BYTES:
                    raise ResultProcessingError("结果压缩包解压后超过允许大小")
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with archive.open(info) as source, target.open("wb") as output:
                        while True:
                            chunk = source.read(128 * 1024)
                            if not chunk:
                                break
                            total_size += len(chunk)
                            if total_size > MAX_RESULT_BYTES:
                                raise ResultProcessingError("结果压缩包解压后超过允许大小")
                            output.write(chunk)
                except BaseException:
                    target.unlink(missing_ok=True)
                    raise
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


def _read_and_parse_provider_payload(raw_path: Path) -> list[dict[str, Any]]:
    return _parse_provider_payload(raw_path.read_text(encoding="utf-8", errors="replace"))


def _process_mineru_extracted(
    job_id: str,
    job_feature: str,
    job_model: str,
    job_page_count: int | None,
    poll_raw: dict[str, Any] | None,
    entries: list[str],
    source_dir: Path,
    result_dir: Path,
) -> dict[str, Any]:
    markdown_candidates = sorted(source_dir.rglob("*.md"), key=lambda p: (p.name.lower() != "full.md", len(p.as_posix())))
    if not markdown_candidates:
        raise ResultProcessingError("MinerU 结果中未找到 Markdown 文件")
    source_md = markdown_candidates[0]
    md_dir = source_md.parent.relative_to(source_dir).as_posix()

    assets_dir = result_dir / "assets" / "mineru"
    assets_root = assets_dir.resolve()
    mapping: dict[str, str] = {}
    artifacts: list[dict[str, str]] = []
    for name in entries:
        suffix = Path(name).suffix.lower()
        if suffix not in IMAGE_EXTENSIONS:
            continue
        rel = posixpath.normpath(name.replace("\\", "/")).lstrip("/")
        if not rel or rel in {".", ".."} or rel.startswith("../") or ".." in rel.split("/"):
            continue
        target = (assets_dir / rel).resolve()
        if not target.is_relative_to(assets_root):
            continue
        source_file = (source_dir / rel).resolve()
        if not source_file.is_relative_to(source_dir.resolve()) or not source_file.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_file, target)
        asset_rel = f"mineru/{rel}"
        asset_url = _asset_url(job_id, asset_rel)
        mapping[rel] = asset_url
        if md_dir != ".":
            rel_from_md = posixpath.relpath(rel, md_dir)
            mapping[rel_from_md] = asset_url
        artifacts.append({"label": Path(rel).name, "path": asset_rel, "url": asset_url, "type": "image"})

    markdown = source_md.read_text(encoding="utf-8", errors="replace")
    markdown = rewrite_markdown_assets(markdown, mapping)
    plain = _strip_markdown(markdown)
    detected_pages = _detect_mineru_page_count(source_dir, poll_raw, job_page_count)
    meta: dict[str, Any] = {"result_kind": "zip", "provider_zip": True, "page_count": detected_pages}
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
        "feature": job_feature,
        "model": job_model,
        "pages": [{"index": 1, "markdown": markdown, "plain_text": plain}],
        "artifacts": artifacts,
        "source_files": entries,
        "meta": meta,
    }
    _json_write(result_dir / "normalized.json", normalized)
    (result_dir / "result.md").write_text(markdown, encoding="utf-8")
    (result_dir / "plain.txt").write_text(plain, encoding="utf-8")
    return normalized


async def _finalize_mineru_zip(
    job: RecognitionJob,
    result_url: str,
    result_dir: Path,
    client: httpx.AsyncClient,
    poll_raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    zip_path = result_dir / "provider-result.zip"
    await download_file(client, result_url, zip_path, limit=MAX_RESULT_BYTES)
    source_dir = result_dir / "source"
    entries = await asyncio.to_thread(_safe_extract_zip, zip_path, source_dir)
    return await asyncio.to_thread(
        _process_mineru_extracted,
        job.id,
        job.feature,
        job.model,
        job.page_count,
        poll_raw,
        entries,
        source_dir,
        result_dir,
    )


async def _finalize_markdown(job: RecognitionJob, result_url: str, result_dir: Path, client: httpx.AsyncClient) -> dict[str, Any]:
    markdown = await download_text(client, result_url)
    plain = _strip_markdown(markdown)
    (result_dir / "provider-result.md").write_text(markdown, encoding="utf-8")
    (result_dir / "result.md").write_text(markdown, encoding="utf-8")
    (result_dir / "plain.txt").write_text(plain, encoding="utf-8")
    page_count = int(job.page_count) if (isinstance(job.page_count, int) and not isinstance(job.page_count, bool) and job.page_count > 0) else 1
    normalized = {
        "version": 1,
        "provider": job.provider,
        "feature": job.feature,
        "model": job.model,
        "pages": [{"index": 1, "markdown": markdown, "plain_text": plain}],
        "artifacts": [],
        "meta": {"result_kind": "markdown", "page_count": page_count},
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
    rows = await asyncio.to_thread(_read_and_parse_provider_payload, raw_path)
    pages: list[dict[str, Any]] = []
    artifacts: list[dict[str, Any]] = []
    semaphore = asyncio.Semaphore(5)
    tasks: list[tuple[asyncio.Task[bool], dict[str, Any], str | None]] = []
    assets_root = (result_dir / "assets").resolve()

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
                for key, label in (("ocrImage", "OCR 可视化"), ("inputImage", "输入预览")):
                    url = item.get(key)
                    if not _is_safe_remote_url(url):
                        continue
                    ext = _extension_from_url(url)
                    asset_rel = f"paddle/page-{page_number:03d}/{key}{ext}"
                    target = (result_dir / "assets" / asset_rel).resolve()
                    if not target.is_relative_to(assets_root):
                        continue
                    task = asyncio.create_task(_download_paddle_image(client, url, target, semaphore))
                    artifact = {"label": f"第 {page_number} 页 · {label}", "path": asset_rel, "url": _asset_url(job.id, asset_rel), "type": "image", "page": page_number}
                    tasks.append((task, artifact, None))
                pages.append({
                    "index": page_number,
                    "markdown": markdown,
                    "plain_text": markdown,
                    "text_count": len(texts),
                    "average_score": round(sum(scores) / len(scores), 5) if scores else None,
                    "artifacts": [],
                })
        else:
            for item in result.get("layoutParsingResults") or []:
                page_number += 1
                markdown_info = item.get("markdown") if isinstance(item.get("markdown"), dict) else {}
                markdown = str(markdown_info.get("text") or "")
                image_map = markdown_info.get("images") if isinstance(markdown_info.get("images"), dict) else {}
                for raw_name, url in image_map.items():
                    if not _is_safe_remote_url(url):
                        continue
                    cleaned = unquote(str(raw_name)).replace("\\", "/").strip()
                    rel = posixpath.normpath(cleaned).lstrip("/")
                    if not rel or rel in {".", ".."} or rel.startswith("../") or ".." in rel.split("/"):
                        continue
                    if Path(rel).suffix.lower() not in IMAGE_EXTENSIONS:
                        rel = f"{rel}.jpg"
                    asset_rel = f"paddle/page-{page_number:03d}/images/{rel}"
                    target = (result_dir / "assets" / asset_rel).resolve()
                    if not target.is_relative_to(assets_root):
                        continue
                    task = asyncio.create_task(_download_paddle_image(client, url, target, semaphore))
                    artifact = {"label": f"第 {page_number} 页 · {Path(rel).name}", "path": asset_rel, "url": _asset_url(job.id, asset_rel), "type": "image", "page": page_number}
                    tasks.append((task, artifact, str(raw_name)))
                output_images = item.get("outputImages") if isinstance(item.get("outputImages"), dict) else {}
                for name, url in output_images.items():
                    if not _is_safe_remote_url(url):
                        continue
                    ext = _extension_from_url(url)
                    asset_rel = f"paddle/page-{page_number:03d}/output/{_safe_name(str(name), 'visual')}{ext}"
                    target = (result_dir / "assets" / asset_rel).resolve()
                    if not target.is_relative_to(assets_root):
                        continue
                    task = asyncio.create_task(_download_paddle_image(client, url, target, semaphore))
                    artifact = {"label": f"第 {page_number} 页 · {str(name)}", "path": asset_rel, "url": _asset_url(job.id, asset_rel), "type": "image", "page": page_number}
                    tasks.append((task, artifact, None))
                pages.append({"index": page_number, "markdown": markdown, "plain_text": "", "artifacts": []})

    if not pages:
        raise ResultProcessingError("PaddleOCR 结果中没有可展示的页面")

    by_page_artifacts: dict[int, list[dict[str, Any]]] = {}
    by_page_mapping: dict[int, dict[str, str]] = {}
    if tasks:
        results = await asyncio.gather(*(task for task, _, _ in tasks), return_exceptions=True)
        for (_, artifact, raw_name), outcome in zip(tasks, results, strict=False):
            if outcome is True:
                page_idx = int(artifact["page"])
                artifacts.append(artifact)
                by_page_artifacts.setdefault(page_idx, []).append(artifact)
                if raw_name is not None:
                    by_page_mapping.setdefault(page_idx, {})[raw_name] = str(artifact["url"])

    for page in pages:
        page_idx = int(page["index"])
        page["artifacts"] = by_page_artifacts.get(page_idx, [])
        if not is_ocr:
            page_mapping = by_page_mapping.get(page_idx)
            if page_mapping:
                page["markdown"] = rewrite_markdown_assets(page["markdown"], page_mapping)
            page["plain_text"] = _strip_markdown(page["markdown"])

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
            normalized = await _finalize_mineru_zip(job, poll.result_url or "", result_dir, client, poll_raw=poll.raw)
        elif poll.result_kind == "markdown":
            normalized = await _finalize_markdown(job, poll.result_url or "", result_dir, client)
        elif poll.result_kind in {"paddle_ocr", "paddle_doc"}:
            normalized = await _finalize_paddle(job, poll.result_url or "", result_dir, client)
        else:
            raise ResultProcessingError("不支持的供应商结果类型")
    await asyncio.to_thread(build_bundle_zip, result_dir)
    result_meta = normalized.get("meta") or {}
    word_path = result_dir / "result.docx"
    page_count = int(result_meta.get("page_count") or 0) or (
        len(normalized.get("pages") or [])
        if poll.result_kind in {"paddle_ocr", "paddle_doc"}
        else (job.page_count or len(normalized.get("pages") or []) or 0)
    )
    summary = {
        "page_count": page_count,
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
