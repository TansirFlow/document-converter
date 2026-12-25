from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from .base import PollResult, ProviderError, SubmissionResult

TIMEOUT = httpx.Timeout(connect=20.0, read=120.0, write=300.0, pool=30.0)


def _message(payload: Any, fallback: str) -> str:
    if isinstance(payload, dict):
        for key in ("err_msg", "errorMsg", "message", "msg", "detail"):
            value = payload.get(key)
            if value:
                return str(value)
        data = payload.get("data")
        if isinstance(data, dict):
            for key in ("err_msg", "errorMsg", "message", "msg"):
                if data.get(key):
                    return str(data[key])
    return fallback


async def _iter_file(path: str):
    with open(path, "rb") as handle:
        while True:
            chunk = await asyncio.to_thread(handle.read, 1024 * 1024)
            if not chunk:
                break
            yield chunk


class MineruAdapter:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _headers(self, *, agent: bool = False) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if not agent and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _auth_error(self, status: int, message: str) -> ProviderError:
        if status in {401, 403}:
            return ProviderError("MinerU Token 无效、过期或无权限，请在管理后台更新", status_code=status)
        if status == 429:
            return ProviderError("MinerU 接口请求过于频繁，请稍后重试", retryable=True, status_code=status)
        return ProviderError(message or f"MinerU 接口请求失败（HTTP {status}）", retryable=status >= 500, status_code=status)

    async def _parse_response(self, response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except Exception:
            payload = None
        if response.status_code >= 400:
            raise self._auth_error(response.status_code, _message(payload, response.text[:300]))
        if not isinstance(payload, dict):
            raise ProviderError("MinerU 返回了无法解析的响应", retryable=True)
        code = payload.get("code")
        if code not in (0, "0", None):
            raise ProviderError(_message(payload, f"MinerU 返回错误：{code}"))
        return payload

    @staticmethod
    def _options(job_options: dict[str, Any], model: str, mode: str, uploaded: bool) -> dict[str, Any]:
        if model == "MinerU-HTML":
            return {}
        out: dict[str, Any] = {}
        if job_options.get("language"):
            out["language"] = str(job_options["language"])
        if job_options.get("isOcr") is not None:
            out["is_ocr"] = bool(job_options["isOcr"])
        if job_options.get("enableFormula") is not None:
            out["enable_formula"] = bool(job_options["enableFormula"])
        if job_options.get("enableTable") is not None:
            out["enable_table"] = bool(job_options["enableTable"])
        formats = job_options.get("extraFormats") or []
        if isinstance(formats, list) and formats and model != "MinerU-HTML":
            out["extra_formats"] = [str(x) for x in formats if str(x) in {"docx", "html", "latex"}]
        if not uploaded and mode == "url" and job_options.get("noCache"):
            out["no_cache"] = True
        return out

    async def submit(
        self,
        *,
        feature: str,
        model: str,
        job_id: str,
        input_mode: str,
        source_url: str | None,
        filename: str | None,
        file_path: str | None,
        content_type: str | None,
        options: dict[str, Any],
    ) -> SubmissionResult:
        if feature == "agent":
            return await self._submit_agent(job_id, input_mode, source_url, filename, file_path, options)
        return await self._submit_precise(job_id, model, input_mode, source_url, filename, file_path, options)

    async def _submit_precise(
        self,
        job_id: str,
        model: str,
        input_mode: str,
        source_url: str | None,
        filename: str | None,
        file_path: str | None,
        options: dict[str, Any],
    ) -> SubmissionResult:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, trust_env=False) as client:
            if input_mode == "url":
                if not source_url:
                    raise ProviderError("缺少文件 URL")
                payload: dict[str, Any] = {"url": source_url, "model_version": model, "data_id": job_id}
                payload.update(self._options(options, model, "url", uploaded=False))
                if options.get("pageRanges"):
                    payload["page_ranges"] = str(options["pageRanges"]).strip()
                try:
                    response = await client.post(
                        f"{self.base_url}/api/v4/extract/task", headers=self._headers(), json=payload
                    )
                except httpx.HTTPError as exc:
                    raise ProviderError("无法连接 MinerU 服务，请稍后重试", retryable=True) from exc
                data = (await self._parse_response(response)).get("data") or {}
                task_id = data.get("task_id")
                if not task_id:
                    raise ProviderError("MinerU 未返回任务 ID")
                return SubmissionResult(str(task_id), {"mode": "url"})

            if not file_path or not filename:
                raise ProviderError("缺少上传文件")
            file_item: dict[str, Any] = {"name": filename, "data_id": job_id}
            if options.get("isOcr") is not None and model != "MinerU-HTML":
                file_item["is_ocr"] = bool(options["isOcr"])
            if options.get("pageRanges"):
                file_item["page_ranges"] = str(options["pageRanges"]).strip()
            payload = {"files": [file_item], "model_version": model}
            payload.update(self._options(options, model, "upload", uploaded=True))
            try:
                response = await client.post(
                    f"{self.base_url}/api/v4/file-urls/batch", headers=self._headers(), json=payload
                )
            except httpx.HTTPError as exc:
                raise ProviderError("无法连接 MinerU 服务，请稍后重试", retryable=True) from exc
            data = (await self._parse_response(response)).get("data") or {}
            batch_id = data.get("batch_id")
            urls = data.get("file_urls") or []
            if not batch_id or not urls:
                raise ProviderError("MinerU 未返回上传地址")
            try:
                import os
                upload_response = await client.put(
                    str(urls[0]), content=_iter_file(file_path), headers={"Content-Length": str(os.path.getsize(file_path))}
                )
            except OSError as exc:
                raise ProviderError("读取本地文件失败") from exc
            except httpx.HTTPError as exc:
                raise ProviderError("上传文件到 MinerU 失败，请稍后重试", retryable=True) from exc
            if upload_response.status_code not in (200, 201, 204):
                raise ProviderError(f"MinerU 文件上传失败（HTTP {upload_response.status_code}）", retryable=upload_response.status_code >= 500)
            return SubmissionResult(str(batch_id), {"mode": "upload", "uploaded": True})

    async def _submit_agent(
        self,
        job_id: str,
        input_mode: str,
        source_url: str | None,
        filename: str | None,
        file_path: str | None,
        options: dict[str, Any],
    ) -> SubmissionResult:
        payload: dict[str, Any] = {}
        if options.get("language"):
            payload["language"] = str(options["language"])
        if options.get("isOcr") is not None:
            payload["is_ocr"] = bool(options["isOcr"])
        if options.get("enableFormula") is not None:
            payload["enable_formula"] = bool(options["enableFormula"])
        if options.get("enableTable") is not None:
            payload["enable_table"] = bool(options["enableTable"])
        if options.get("pageRange"):
            payload["page_range"] = str(options["pageRange"]).strip()

        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, trust_env=False) as client:
            if input_mode == "url":
                if not source_url:
                    raise ProviderError("缺少文件 URL")
                payload["url"] = source_url
                try:
                    response = await client.post(
                        f"{self.base_url}/api/v1/agent/parse/url", headers=self._headers(agent=True), json=payload
                    )
                except httpx.HTTPError as exc:
                    raise ProviderError("无法连接 MinerU Agent 服务，请稍后重试", retryable=True) from exc
                data = (await self._parse_response(response)).get("data") or {}
                task_id = data.get("task_id")
                if not task_id:
                    raise ProviderError("MinerU Agent 未返回任务 ID")
                return SubmissionResult(str(task_id), {"mode": "url"})

            if not file_path or not filename:
                raise ProviderError("缺少上传文件")
            payload["file_name"] = filename
            try:
                response = await client.post(
                    f"{self.base_url}/api/v1/agent/parse/file", headers=self._headers(agent=True), json=payload
                )
            except httpx.HTTPError as exc:
                raise ProviderError("无法连接 MinerU Agent 服务，请稍后重试", retryable=True) from exc
            data = (await self._parse_response(response)).get("data") or {}
            task_id = data.get("task_id")
            upload_url = data.get("file_url")
            if not task_id or not upload_url:
                raise ProviderError("MinerU Agent 未返回上传地址")
            try:
                import os
                upload_response = await client.put(
                    str(upload_url), content=_iter_file(file_path), headers={"Content-Length": str(os.path.getsize(file_path))}
                )
            except OSError as exc:
                raise ProviderError("读取本地文件失败") from exc
            except httpx.HTTPError as exc:
                raise ProviderError("上传文件到 MinerU Agent 失败，请稍后重试", retryable=True) from exc
            if upload_response.status_code not in (200, 201, 204):
                raise ProviderError(f"MinerU Agent 文件上传失败（HTTP {upload_response.status_code}）", retryable=upload_response.status_code >= 500)
            return SubmissionResult(str(task_id), {"mode": "upload", "uploaded": True})

    async def poll(self, *, feature: str, provider_job_id: str, meta: dict[str, Any]) -> PollResult:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, trust_env=False) as client:
            try:
                if feature == "agent":
                    url = f"{self.base_url}/api/v1/agent/parse/{provider_job_id}"
                    response = await client.get(url, headers=self._headers(agent=True))
                    data = (await self._parse_response(response)).get("data") or {}
                    state = str(data.get("state") or "")
                    if state == "done":
                        markdown_url = data.get("markdown_url")
                        if not markdown_url:
                            return PollResult("failed", error="MinerU Agent 已完成但未返回下载地址")
                        return PollResult("succeeded", 100, "解析完成", result_url=str(markdown_url), result_kind="markdown", raw=data)
                    if state == "failed":
                        return PollResult("failed", error=str(data.get("err_msg") or "MinerU Agent 解析失败"), raw=data)
                    if state in {"pending", "waiting-file", "uploading"}:
                        return PollResult("queued", 12, "等待 MinerU Agent 处理", raw=data)
                    return PollResult("running", 55, "MinerU Agent 正在解析", raw=data)

                if meta.get("mode") == "upload":
                    url = f"{self.base_url}/api/v4/extract-results/batch/{provider_job_id}"
                else:
                    url = f"{self.base_url}/api/v4/extract/task/{provider_job_id}"
                response = await client.get(url, headers=self._headers())
                data = (await self._parse_response(response)).get("data") or {}
                item = data
                if meta.get("mode") == "upload":
                    batch_results = data.get("extract_result") or []
                    if isinstance(batch_results, list):
                        item = batch_results[0] if batch_results else {}
                    elif isinstance(batch_results, dict):
                        item = batch_results
                state = str(item.get("state") or "")
                if state == "done":
                    zip_url = item.get("full_zip_url")
                    if not zip_url:
                        return PollResult("failed", error="MinerU 已完成但未返回结果压缩包", raw=item)
                    return PollResult("succeeded", 100, "解析完成", result_url=str(zip_url), result_kind="zip", raw=item)
                if state == "failed":
                    return PollResult("failed", error=str(item.get("err_msg") or "MinerU 解析失败"), raw=item)
                progress_data = item.get("extract_progress") or {}
                total = int(progress_data.get("total_pages") or 0)
                extracted = int(progress_data.get("extracted_pages") or 0)
                if state in {"pending", "waiting-file", "uploading"}:
                    return PollResult("queued", 15, "等待 MinerU 处理", raw=item)
                if total > 0:
                    progress = min(95, max(20, int(extracted / total * 80) + 15))
                    message = f"正在解析：{extracted}/{total} 页"
                else:
                    progress = 45
                    message = "MinerU 正在解析文档"
                return PollResult("running", progress, message, raw=item)
            except ProviderError:
                raise
            except httpx.HTTPError as exc:
                raise ProviderError("查询 MinerU 任务状态失败，将自动重试", retryable=True) from exc
