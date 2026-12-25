from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from .base import PollResult, ProviderError, SubmissionResult

TIMEOUT = httpx.Timeout(connect=20.0, read=120.0, write=300.0, pool=30.0)


def _upload_file_sync(
    endpoint: str,
    headers: dict[str, str],
    form: dict[str, str],
    file_path: str,
    filename: str,
    content_type: str | None,
) -> httpx.Response:
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False) as client:
        with open(file_path, "rb") as handle:
            files = {"file": (filename, handle, content_type or "application/octet-stream")}
            return client.post(endpoint, headers=headers, data=form, files=files)


def _message(payload: Any, fallback: str) -> str:
    if isinstance(payload, dict):
        for key in ("errorMsg", "message", "msg", "detail", "error"):
            value = payload.get(key)
            if value:
                return str(value)
        data = payload.get("data")
        if isinstance(data, dict) and data.get("errorMsg"):
            return str(data["errorMsg"])
    return fallback


class PaddleAdapter:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}

    def _error(self, status: int, message: str) -> ProviderError:
        if status in {401, 403}:
            return ProviderError("PaddleOCR Access Token 无效、过期或无权限，请在管理后台更新", status_code=status)
        if status == 429:
            return ProviderError("PaddleOCR 接口请求过于频繁，请稍后重试", retryable=True, status_code=status)
        if status == 413:
            return ProviderError("文件超过 PaddleOCR 接口大小限制", status_code=status)
        return ProviderError(message or f"PaddleOCR 接口请求失败（HTTP {status}）", retryable=status >= 500, status_code=status)

    async def _parse(self, response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except Exception:
            payload = None
        if 300 <= response.status_code < 400:
            raise ProviderError(f"PaddleOCR 接口返回了重定向（HTTP {response.status_code}）", status_code=response.status_code)
        if response.status_code >= 400:
            raise self._error(response.status_code, _message(payload, response.text[:300]))
        if not isinstance(payload, dict):
            raise ProviderError("PaddleOCR 返回了无法解析的响应", retryable=True)
        if payload.get("code") not in (0, "0", None) or payload.get("errorCode") not in (None, 0, "0"):
            raise ProviderError(_message(payload, "PaddleOCR 返回了任务错误"))
        return payload

    @staticmethod
    def _optional_payload(options: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
        payload = dict(options)
        payload.pop("exportWord", None)
        page_ranges = payload.pop("pageRanges", None)
        payload = {k: v for k, v in payload.items() if v is not None}
        return payload, (str(page_ranges).strip() if page_ranges else None)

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
        optional, page_ranges = self._optional_payload(options)
        endpoint = f"{self.base_url}/api/v2/ocr/jobs"
        if input_mode == "url":
            if not source_url:
                raise ProviderError("缺少文件 URL")
            body: dict[str, Any] = {"fileUrl": source_url, "model": model, "optionalPayload": optional}
            if page_ranges:
                body["pageRanges"] = page_ranges
            async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False, trust_env=False) as client:
                try:
                    response = await client.post(endpoint, headers=self._headers(), json=body)
                except httpx.HTTPError as exc:
                    raise ProviderError("无法连接 PaddleOCR 服务，请稍后重试", retryable=True) from exc
        else:
            if not file_path or not filename:
                raise ProviderError("缺少上传文件")
            form: dict[str, str] = {"model": model, "optionalPayload": json.dumps(optional, ensure_ascii=False)}
            if page_ranges:
                form["pageRanges"] = page_ranges
            try:
                response = await asyncio.to_thread(
                    _upload_file_sync,
                    endpoint,
                    self._headers(),
                    form,
                    file_path,
                    filename,
                    content_type,
                )
            except OSError as exc:
                raise ProviderError("读取上传文件失败") from exc
            except httpx.HTTPError as exc:
                raise ProviderError("无法连接 PaddleOCR 服务，请稍后重试", retryable=True) from exc
        data = (await self._parse(response)).get("data") or {}
        job_id_value = data.get("jobId") or data.get("job_id")
        if not job_id_value:
            raise ProviderError("PaddleOCR 未返回任务 ID")
        return SubmissionResult(str(job_id_value), {"feature": feature, "model": model})

    async def poll(self, *, feature: str, provider_job_id: str, meta: dict[str, Any]) -> PollResult:
        endpoint = f"{self.base_url}/api/v2/ocr/jobs/{provider_job_id}"
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False, trust_env=False) as client:
            try:
                response = await client.get(endpoint, headers=self._headers())
            except httpx.HTTPError as exc:
                raise ProviderError("查询 PaddleOCR 任务状态失败，将自动重试", retryable=True) from exc
            data = (await self._parse(response)).get("data") or {}
            state = str(data.get("state") or "")
            if state == "done":
                result_url = (data.get("resultUrl") or {}).get("jsonUrl")
                if not result_url:
                    return PollResult("failed", error="PaddleOCR 已完成但未返回结果地址", raw=data)
                kind = "paddle_ocr" if feature == "ocr" else "paddle_doc"
                return PollResult("succeeded", 100, "识别完成", result_url=str(result_url), result_kind=kind, raw=data)
            if state == "failed":
                return PollResult("failed", error=str(data.get("errorMsg") or "PaddleOCR 识别失败"), raw=data)
            progress_data = data.get("extractProgress") or {}
            total = int(progress_data.get("totalPages") or 0)
            extracted = int(progress_data.get("extractedPages") or 0)
            if state == "pending":
                return PollResult("queued", 12, "任务已进入 PaddleOCR 队列", raw=data)
            if total > 0:
                progress = min(95, max(20, int(extracted / total * 78) + 17))
                message = f"PaddleOCR 正在识别：{extracted}/{total} 页"
            else:
                progress = 45
                message = "PaddleOCR 正在识别文档"
            return PollResult("running", progress, message, raw=data)
