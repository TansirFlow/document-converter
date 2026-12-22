from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select

from ..config import Settings, get_settings
from ..database import SessionLocal
from ..models import ProviderConfig, RecognitionJob, utcnow
from ..security import decrypt_secret
from .providers.base import ProviderError
from .providers.mineru import MineruAdapter
from .providers.paddle import PaddleAdapter
from .result_parser import ResultProcessingError, finalize_job_result

logger = logging.getLogger("docflow.jobs")


def _loads(value: str | None) -> dict[str, Any]:
    try:
        data = json.loads(value or "{}")
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


class JobRunner:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._wakeup = asyncio.Event()
        self._stop = False
        self._loop_task: asyncio.Task[None] | None = None
        self._in_flight: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    async def start(self) -> None:
        if not self.settings.job_runner_enabled:
            return
        self._recover_interrupted()
        self._loop_task = asyncio.create_task(self._loop(), name="docflow-job-dispatcher")

    async def stop(self) -> None:
        self._stop = True
        self._wakeup.set()
        if self._loop_task:
            self._loop_task.cancel()
        for task in list(self._tasks):
            task.cancel()
        tasks = [t for t in [self._loop_task, *self._tasks] if t]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def notify(self) -> None:
        self._wakeup.set()

    def _recover_interrupted(self) -> None:
        db = SessionLocal()
        try:
            jobs = db.scalars(select(RecognitionJob).where(RecognitionJob.status == "submitting")).all()
            for job in jobs:
                job.status = "failed"
                job.error_message = "服务在提交阶段重启，任务未确认提交，请重新提交"
                job.completed_at = utcnow()
                job.progress_message = "提交被中断"
            db.commit()
        finally:
            db.close()

    async def _loop(self) -> None:
        while not self._stop:
            try:
                self._wakeup.clear()
                db = SessionLocal()
                try:
                    ids = list(db.scalars(
                        select(RecognitionJob.id)
                        .where(RecognitionJob.status.in_(["queued", "processing"]))
                        .order_by(RecognitionJob.created_at.asc())
                        .limit(30)
                    ).all())
                finally:
                    db.close()
                for job_id in ids:
                    if job_id in self._in_flight:
                        continue
                    self._in_flight.add(job_id)
                    task = asyncio.create_task(self._handle_job(job_id), name=f"docflow-job-{job_id}")
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
                try:
                    await asyncio.wait_for(self._wakeup.wait(), timeout=max(0.5, self.settings.job_poll_seconds))
                except asyncio.TimeoutError:
                    pass
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("job dispatcher loop failed")
                await asyncio.sleep(2)

    def _adapter(self, config: ProviderConfig) -> MineruAdapter | PaddleAdapter:
        token = decrypt_secret(config.api_key_encrypted)
        if config.provider == "mineru":
            return MineruAdapter(config.base_url, token)
        if config.provider == "paddle":
            return PaddleAdapter(config.base_url, token)
        raise ProviderError("不支持的供应商")

    def _load_job(self, job_id: str) -> tuple[RecognitionJob, dict[str, Any]] | None:
        db = SessionLocal()
        try:
            job = db.get(RecognitionJob, job_id)
            if not job:
                return None
            return job, _loads(job.provider_meta_json)
        finally:
            db.close()

    def _mark_failed(self, job_id: str, message: str) -> None:
        db = SessionLocal()
        try:
            job = db.get(RecognitionJob, job_id)
            if not job or job.status in {"succeeded", "failed", "cancelled"}:
                return
            job.status = "failed"
            job.error_message = message[:2000]
            job.progress_message = "处理失败"
            job.completed_at = utcnow()
            if job.created_at:
                job.duration_ms = max(0, int((job.completed_at - job.created_at).total_seconds() * 1000))
            db.commit()
        finally:
            db.close()

    def _mark_cancelled(self, job_id: str) -> None:
        db = SessionLocal()
        try:
            job = db.get(RecognitionJob, job_id)
            if not job or job.status in {"succeeded", "failed", "cancelled"}:
                return
            job.status = "cancelled"
            job.progress_message = "已取消"
            job.completed_at = utcnow()
            db.commit()
        finally:
            db.close()

    async def _handle_job(self, job_id: str) -> None:
        try:
            loaded = self._load_job(job_id)
            if not loaded:
                return
            job, meta = loaded
            if job.cancel_requested:
                self._mark_cancelled(job_id)
                return
            if job.status == "failed" or job.status == "succeeded" or job.status == "cancelled":
                return

            db = SessionLocal()
            try:
                job = db.get(RecognitionJob, job_id)
                if not job or job.cancel_requested:
                    if job:
                        job.status = "cancelled"
                        job.progress_message = "已取消"
                        job.completed_at = utcnow()
                        db.commit()
                    return
                if job.status == "queued" or (job.status == "processing" and not job.provider_job_id):
                    if job.status == "queued":
                        job.status = "submitting"
                        job.progress = 5
                        job.progress_message = "正在提交到供应商"
                        db.commit()
                    else:
                        job.status = "submitting"
                        job.progress_message = "正在重新提交"
                        db.commit()
                    config = db.get(ProviderConfig, job.provider)
                    if not config or not config.enabled:
                        raise ProviderError("该供应商当前已被管理员停用")
                    if job.provider == "paddle" or (job.provider == "mineru" and job.feature == "precise"):
                        if not config.api_key_encrypted:
                            raise ProviderError("供应商尚未配置 API 凭证，请联系管理员")
                    adapter = self._adapter(config)
                    options = _loads(job.options_json)
                    try:
                        submission = await adapter.submit(
                            feature=job.feature,
                            model=job.model,
                            job_id=job.id,
                            input_mode=job.input_mode,
                            source_url=job.source_url,
                            filename=job.original_filename,
                            file_path=str(self.settings.data_dir / job.stored_input_path) if job.stored_input_path else None,
                            content_type=job.content_type,
                            options=options,
                        )
                    except ProviderError:
                        raise
                    except Exception as exc:
                        raise ProviderError("提交到供应商时发生异常，请稍后重试") from exc
                    job.provider_job_id = submission.provider_job_id
                    meta = dict(submission.meta)
                    meta["poll_failures"] = 0
                    job.provider_meta_json = json.dumps(meta, ensure_ascii=False)
                    job.status = "processing"
                    job.progress = 18
                    job.progress_message = "供应商已接收，等待处理"
                    job.submitted_at = utcnow()
                    job.error_message = None
                    db.commit()
            except ProviderError as exc:
                db.rollback()
                if exc.retryable:
                    self._mark_failed(job_id, exc.message + "。为避免重复任务，本次未自动重试，请重新提交。")
                else:
                    current = db.get(RecognitionJob, job_id)
                    if current:
                        current.status = "failed"
                        current.error_message = exc.message[:2000]
                        current.progress_message = "提交失败"
                        current.completed_at = utcnow()
                        db.commit()
                return
            except Exception:
                db.rollback()
                logger.exception("job submission failed: %s", job_id)
                self._mark_failed(job_id, "提交任务时发生内部错误，请稍后重试")
                return
            finally:
                db.close()

            await self._poll_until_done(job_id)
        finally:
            self._in_flight.discard(job_id)

    async def _poll_until_done(self, job_id: str) -> None:
        poll_failures = 0
        finalize_failures = 0
        while not self._stop:
            loaded = self._load_job(job_id)
            if not loaded:
                return
            job, meta = loaded
            if job.cancel_requested:
                self._mark_cancelled(job_id)
                return
            if job.status != "processing" or not job.provider_job_id:
                return
            if job.created_at and utcnow() - job.created_at > timedelta(minutes=self.settings.max_job_minutes):
                self._mark_failed(job_id, "任务处理超时，请缩小页码范围或稍后重试")
                return

            db = SessionLocal()
            try:
                config = db.get(ProviderConfig, job.provider)
                if not config or not config.enabled:
                    self._mark_failed(job_id, "供应商已被管理员停用")
                    return
                try:
                    adapter = self._adapter(config)
                    result = await adapter.poll(feature=job.feature, provider_job_id=job.provider_job_id, meta=meta)
                except ProviderError as exc:
                    db.rollback()
                    if not exc.retryable:
                        self._mark_failed(job_id, exc.message)
                        return
                    poll_failures += 1
                    meta["poll_failures"] = poll_failures
                    current = db.get(RecognitionJob, job_id)
                    if current:
                        current.provider_meta_json = json.dumps(meta, ensure_ascii=False)
                        current.progress_message = f"供应商服务暂时不可用，正在重试（{poll_failures}/5）"
                        db.commit()
                        if poll_failures >= 5:
                            current.status = "failed"
                            current.error_message = "连续查询供应商任务失败，请稍后重新提交"
                            current.completed_at = utcnow()
                            current.progress_message = "查询失败"
                            db.commit()
                            return
                    await asyncio.sleep(max(3.0, self.settings.job_poll_seconds))
                    continue
                except Exception:
                    db.rollback()
                    logger.exception("unexpected provider polling failure: %s", job_id)
                    poll_failures += 1
                    if poll_failures >= 5:
                        self._mark_failed(job_id, "查询任务状态失败，请稍后重试")
                        return
                    await asyncio.sleep(max(3.0, self.settings.job_poll_seconds))
                    continue

                poll_failures = 0
                meta["poll_failures"] = 0
                if result.state == "failed":
                    current = db.get(RecognitionJob, job_id)
                    if current:
                        current.status = "failed"
                        current.error_message = (result.error or "供应商解析失败")[:2000]
                        current.progress_message = "解析失败"
                        current.provider_meta_json = json.dumps(meta, ensure_ascii=False)
                        current.completed_at = utcnow()
                        if current.created_at:
                            current.duration_ms = max(0, int((current.completed_at - current.created_at).total_seconds() * 1000))
                        db.commit()
                    return

                if result.state == "succeeded":
                    current = db.get(RecognitionJob, job_id)
                    if not current:
                        return
                    current.progress = max(current.progress, 96)
                    current.progress_message = "正在下载并整理结果"
                    current.provider_meta_json = json.dumps(meta, ensure_ascii=False)
                    db.commit()
                    try:
                        summary = await finalize_job_result(current, result, self.settings.result_dir)
                    except ResultProcessingError as exc:
                        db.rollback()
                        finalize_failures += 1
                        if finalize_failures >= 3:
                            self._mark_failed(job_id, f"结果文件处理失败：{exc}")
                            return
                        await asyncio.sleep(max(3.0, self.settings.job_poll_seconds))
                        continue
                    except Exception:
                        db.rollback()
                        logger.exception("result finalization failed: %s", job_id)
                        finalize_failures += 1
                        if finalize_failures >= 3:
                            self._mark_failed(job_id, "供应商已完成解析，但结果整理失败，请稍后重新提交")
                            return
                        await asyncio.sleep(max(3.0, self.settings.job_poll_seconds))
                        continue
                    current = db.get(RecognitionJob, job_id)
                    if not current:
                        return
                    current.status = "succeeded"
                    current.progress = 100
                    current.progress_message = "解析完成"
                    current.error_message = None
                    current.result_summary_json = json.dumps(summary, ensure_ascii=False)
                    if summary.get("page_count"):
                        current.page_count = int(summary["page_count"])
                    current.completed_at = utcnow()
                    if current.created_at:
                        current.duration_ms = max(0, int((current.completed_at - current.created_at).total_seconds() * 1000))
                    db.commit()
                    return

                current = db.get(RecognitionJob, job_id)
                if not current:
                    return
                current.progress = max(current.progress, min(95, int(result.progress or 20)))
                current.progress_message = (result.message or "供应商正在处理")[:500]
                current.provider_meta_json = json.dumps(meta, ensure_ascii=False)
                db.commit()
            finally:
                db.close()

            await asyncio.sleep(max(1.0, self.settings.job_poll_seconds))


_runner: JobRunner | None = None


def get_job_runner() -> JobRunner:
    global _runner
    if _runner is None:
        _runner = JobRunner(get_settings())
    return _runner
