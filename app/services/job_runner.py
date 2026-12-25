from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import case, delete, select, update

from ..config import Settings, get_settings
from ..database import SessionLocal
from ..models import AuditLog, AuthSession, ProviderConfig, RecognitionJob, utcnow
from ..security import decrypt_secret
from .providers.base import ProviderError
from .providers.mineru import MineruAdapter
from .providers.paddle import PaddleAdapter
from .result_parser import ResultProcessingError, finalize_job_result

logger = logging.getLogger("docflow.jobs")
MAINTENANCE_INTERVAL_SECONDS = 900
PREVIEW_TTL_SECONDS = 24 * 3600
MAX_CONCURRENT_HEAVY_WORK = 6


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
        self._work_sem = asyncio.Semaphore(MAX_CONCURRENT_HEAVY_WORK)
        self._last_maintenance = 0.0

    async def start(self) -> None:
        if not self.settings.job_runner_enabled:
            return
        await asyncio.to_thread(self._recover_interrupted)
        await asyncio.to_thread(self._run_maintenance, tuple(self._in_flight))
        self._last_maintenance = time.monotonic()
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

    def is_in_flight(self, job_id: str) -> bool:
        return job_id in self._in_flight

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

    def _run_maintenance(self, in_flight: tuple[str, ...] | None = None) -> None:
        db = SessionLocal()
        try:
            now = utcnow()
            result = db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
            if result.rowcount:
                logger.info("pruned %s expired auth sessions", result.rowcount)

            stale_cutoff = now - timedelta(minutes=15)
            stale_stmt = select(RecognitionJob).where(
                RecognitionJob.status == "submitting",
                RecognitionJob.updated_at < stale_cutoff,
            )
            active_ids = tuple(self._in_flight) if in_flight is None else tuple(in_flight)
            if active_ids:
                stale_stmt = stale_stmt.where(RecognitionJob.id.not_in(active_ids))
            stale_jobs = db.scalars(stale_stmt).all()
            for job in stale_jobs:
                job.status = "failed"
                job.error_message = "任务提交超时未响应，请重新提交"
                job.progress_message = "提交超时"
                job.completed_at = now
                if job.created_at:
                    job.duration_ms = max(0, int((now - job.created_at).total_seconds() * 1000))
            if stale_jobs:
                logger.warning("marked %s stale submitting jobs as failed", len(stale_jobs))

            retention_days = int(getattr(self.settings, "audit_log_retention_days", 180) or 180)
            if retention_days > 0:
                audit_cutoff = now - timedelta(days=retention_days)
                audit_result = db.execute(delete(AuditLog).where(AuditLog.created_at < audit_cutoff))
                if audit_result.rowcount:
                    logger.info("pruned %s expired audit logs", audit_result.rowcount)

            db.commit()
        except Exception:
            db.rollback()
            logger.exception("periodic database maintenance failed")
        finally:
            db.close()

        preview_root = (self.settings.temp_dir / "previews").resolve()
        if preview_root.is_dir():
            cutoff = datetime.now().timestamp() - PREVIEW_TTL_SECONDS
            try:
                for item in preview_root.iterdir():
                    if item.is_dir() and item.stat().st_mtime < cutoff:
                        shutil.rmtree(item, ignore_errors=True)
            except OSError:
                pass

    def _fetch_pending_job_ids(self, exclude_ids: tuple[str, ...]) -> list[str]:
        db = SessionLocal()
        try:
            stmt = select(RecognitionJob.id).where(RecognitionJob.status.in_(["queued", "processing"]))
            if exclude_ids:
                stmt = stmt.where(RecognitionJob.id.not_in(exclude_ids))
            stmt = stmt.order_by(RecognitionJob.created_at.asc()).limit(30)
            return list(db.scalars(stmt).all())
        finally:
            db.close()

    async def _loop(self) -> None:
        while not self._stop:
            try:
                self._wakeup.clear()
                now_mono = time.monotonic()
                if now_mono - self._last_maintenance >= MAINTENANCE_INTERVAL_SECONDS:
                    self._last_maintenance = now_mono
                    await asyncio.to_thread(self._run_maintenance, tuple(self._in_flight))

                ids = await asyncio.to_thread(self._fetch_pending_job_ids, tuple(self._in_flight))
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

    @staticmethod
    def _adapter_from_values(provider: str, base_url: str, api_key_encrypted: str | None) -> MineruAdapter | PaddleAdapter:
        token = decrypt_secret(api_key_encrypted)
        if provider == "mineru":
            return MineruAdapter(base_url, token)
        if provider == "paddle":
            return PaddleAdapter(base_url, token)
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

    def _mark_failed(self, job_id: str, message: str, progress_message: str = "处理失败") -> None:
        db = SessionLocal()
        try:
            job = db.get(RecognitionJob, job_id)
            if not job or job.status in {"succeeded", "failed", "cancelled"}:
                return
            job.status = "failed"
            job.error_message = message[:2000]
            job.progress_message = progress_message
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

    def _prepare_submission(self, job_id: str) -> dict[str, Any] | None:
        db = SessionLocal()
        try:
            now = utcnow()
            claim = db.execute(
                update(RecognitionJob)
                .where(
                    RecognitionJob.id == job_id,
                    RecognitionJob.status == "queued",
                    RecognitionJob.cancel_requested.is_(False),
                )
                .values(
                    status="submitting",
                    progress=case((RecognitionJob.progress < 5, 5), else_=RecognitionJob.progress),
                    progress_message="正在提交到供应商",
                    updated_at=now,
                )
            )
            db.commit()

            job = db.get(RecognitionJob, job_id)
            if not job:
                return None

            if claim.rowcount == 0:
                if job.cancel_requested:
                    if job.status not in {"succeeded", "failed", "cancelled"}:
                        job.status = "cancelled"
                        job.progress_message = "已取消"
                        job.completed_at = utcnow()
                        db.commit()
                    return None
                if job.status in {"failed", "succeeded", "cancelled"}:
                    return None
                if job.status == "processing" and job.provider_job_id:
                    return {"already_submitted": True}
                return None

            config = db.get(ProviderConfig, job.provider)
            if not config or not config.enabled:
                raise ProviderError("该供应商当前已被管理员停用")
            if job.provider == "paddle" or (job.provider == "mineru" and job.feature == "precise"):
                if not config.api_key_encrypted:
                    raise ProviderError("供应商尚未配置 API 凭证，请联系管理员")
            adapter = self._adapter_from_values(config.provider, config.base_url, config.api_key_encrypted)
            return {
                "already_submitted": False,
                "adapter": adapter,
                "feature": job.feature,
                "model": job.model,
                "job_id": job.id,
                "input_mode": job.input_mode,
                "source_url": job.source_url,
                "filename": job.original_filename,
                "file_path": str(self.settings.data_dir / job.stored_input_path) if job.stored_input_path else None,
                "content_type": job.content_type,
                "options": _loads(job.options_json),
            }
        finally:
            db.close()

    def _record_submission(self, job_id: str, provider_job_id: str, meta: dict[str, Any]) -> bool:
        db = SessionLocal()
        try:
            job = db.get(RecognitionJob, job_id)
            if not job:
                return False
            job.provider_job_id = provider_job_id
            next_meta = dict(meta)
            next_meta["poll_failures"] = 0
            job.provider_meta_json = json.dumps(next_meta, ensure_ascii=False)
            job.submitted_at = utcnow()
            if job.cancel_requested:
                job.status = "cancelled"
                job.progress_message = "已取消"
                job.completed_at = utcnow()
                db.commit()
                return False
            job.status = "processing"
            job.progress = 18
            job.progress_message = "供应商已接收，等待处理"
            job.error_message = None
            db.commit()
            return True
        finally:
            db.close()

    async def _handle_job(self, job_id: str) -> None:
        try:
            try:
                prepared = await asyncio.to_thread(self._prepare_submission, job_id)
            except ProviderError as exc:
                await asyncio.to_thread(self._mark_failed, job_id, exc.message, "提交失败")
                return
            except Exception:
                logger.exception("job preparation failed: %s", job_id)
                await asyncio.to_thread(self._mark_failed, job_id, "准备任务时发生内部错误，请稍后重试", "提交失败")
                return

            if not prepared:
                return

            if not prepared["already_submitted"]:
                try:
                    async with self._work_sem:
                        submission = await prepared["adapter"].submit(
                            feature=prepared["feature"],
                            model=prepared["model"],
                            job_id=prepared["job_id"],
                            input_mode=prepared["input_mode"],
                            source_url=prepared["source_url"],
                            filename=prepared["filename"],
                            file_path=prepared["file_path"],
                            content_type=prepared["content_type"],
                            options=prepared["options"],
                        )
                except ProviderError as exc:
                    msg = exc.message + "。为避免重复任务，本次未自动重试，请重新提交。" if exc.retryable else exc.message
                    await asyncio.to_thread(self._mark_failed, job_id, msg, "提交失败")
                    return
                except Exception:
                    logger.exception("job submission failed: %s", job_id)
                    await asyncio.to_thread(self._mark_failed, job_id, "提交任务时发生内部错误，请稍后重试", "提交失败")
                    return

                recorded = await asyncio.to_thread(self._record_submission, job_id, submission.provider_job_id, submission.meta)
                if not recorded:
                    return

            await self._poll_until_done(job_id)
        finally:
            self._in_flight.discard(job_id)

    def _load_poll_context(self, job_id: str) -> tuple[RecognitionJob, dict[str, Any], MineruAdapter | PaddleAdapter] | None:
        db = SessionLocal()
        try:
            job = db.get(RecognitionJob, job_id)
            if not job:
                return None
            if job.cancel_requested:
                job.status = "cancelled"
                job.progress_message = "已取消"
                job.completed_at = utcnow()
                db.commit()
                return None
            if job.status != "processing" or not job.provider_job_id:
                return None
            if job.created_at and utcnow() - job.created_at > timedelta(minutes=self.settings.max_job_minutes):
                job.status = "failed"
                job.error_message = "任务处理超时，请缩小页码范围或稍后重试"
                job.progress_message = "处理失败"
                job.completed_at = utcnow()
                job.duration_ms = max(0, int((job.completed_at - job.created_at).total_seconds() * 1000))
                db.commit()
                return None
            config = db.get(ProviderConfig, job.provider)
            if not config or not config.enabled:
                job.status = "failed"
                job.error_message = "供应商已被管理员停用"
                job.progress_message = "处理失败"
                job.completed_at = utcnow()
                db.commit()
                return None
            adapter = self._adapter_from_values(config.provider, config.base_url, config.api_key_encrypted)
            meta = _loads(job.provider_meta_json)
            db.expunge(job)
            return job, meta, adapter
        finally:
            db.close()

    def _update_poll_progress(self, job_id: str, progress: int, message: str, meta: dict[str, Any]) -> None:
        db = SessionLocal()
        try:
            current = db.get(RecognitionJob, job_id)
            if not current or current.status != "processing":
                return
            current.progress = max(current.progress, progress)
            current.progress_message = message[:500]
            current.provider_meta_json = json.dumps(meta, ensure_ascii=False)
            db.commit()
        finally:
            db.close()

    def _mark_succeeded(self, job_id: str, summary: dict[str, Any]) -> None:
        cleanup_result = False
        db = SessionLocal()
        try:
            current = db.get(RecognitionJob, job_id)
            if current is None:
                cleanup_result = True
                return
            if current.cancel_requested:
                if current.status not in {"succeeded", "failed", "cancelled"}:
                    current.status = "cancelled"
                    current.progress_message = "已取消"
                    current.completed_at = utcnow()
                    db.commit()
                cleanup_result = True
                return
            if current.status in {"succeeded", "failed", "cancelled"}:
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
        finally:
            db.close()
            if cleanup_result:
                result_root = self.settings.result_dir.resolve()
                result_target = (self.settings.result_dir / job_id).resolve()
                if result_target.is_relative_to(result_root):
                    shutil.rmtree(result_target, ignore_errors=True)

    async def _poll_until_done(self, job_id: str) -> None:
        poll_failures: int | None = None
        finalize_failures = 0
        while not self._stop:
            try:
                ctx = await asyncio.to_thread(self._load_poll_context, job_id)
            except ProviderError as exc:
                await asyncio.to_thread(self._mark_failed, job_id, exc.message)
                return
            except Exception:
                logger.exception("failed to load poll context: %s", job_id)
                await asyncio.to_thread(self._mark_failed, job_id, "加载任务配置失败，请稍后重试")
                return
            if not ctx:
                return
            job, meta, adapter = ctx
            if poll_failures is None:
                try:
                    poll_failures = max(0, int(meta.get("poll_failures") or 0))
                except (TypeError, ValueError):
                    poll_failures = 0

            try:
                result = await adapter.poll(feature=job.feature, provider_job_id=job.provider_job_id or "", meta=meta)
            except ProviderError as exc:
                if not exc.retryable:
                    await asyncio.to_thread(self._mark_failed, job_id, exc.message)
                    return
                poll_failures += 1
                meta["poll_failures"] = poll_failures
                if poll_failures >= 5:
                    await asyncio.to_thread(self._mark_failed, job_id, "连续查询供应商任务失败，请稍后重新提交", "查询失败")
                    return
                await asyncio.to_thread(
                    self._update_poll_progress,
                    job_id,
                    job.progress,
                    f"供应商服务暂时不可用，正在重试（{poll_failures}/5）",
                    meta,
                )
                delay = min(30.0, max(3.0, self.settings.job_poll_seconds) * (2 ** (poll_failures - 1)))
                await asyncio.sleep(delay)
                continue
            except Exception:
                logger.exception("unexpected provider polling failure: %s", job_id)
                poll_failures += 1
                meta["poll_failures"] = poll_failures
                if poll_failures >= 5:
                    await asyncio.to_thread(self._mark_failed, job_id, "查询任务状态失败，请稍后重试", "查询失败")
                    return
                await asyncio.to_thread(
                    self._update_poll_progress,
                    job_id,
                    job.progress,
                    f"查询任务状态暂时异常，正在重试（{poll_failures}/5）",
                    meta,
                )
                delay = min(30.0, max(3.0, self.settings.job_poll_seconds) * (2 ** (poll_failures - 1)))
                await asyncio.sleep(delay)
                continue

            poll_failures = 0
            meta["poll_failures"] = 0
            if result.state == "failed":
                await asyncio.to_thread(self._mark_failed, job_id, result.error or "供应商解析失败", "解析失败")
                return

            if result.state == "succeeded":
                await asyncio.to_thread(self._update_poll_progress, job_id, 96, "正在下载并整理结果", meta)
                try:
                    async with self._work_sem:
                        summary = await finalize_job_result(job, result, self.settings.result_dir)
                except ResultProcessingError as exc:
                    finalize_failures += 1
                    if finalize_failures >= 3:
                        await asyncio.to_thread(self._mark_failed, job_id, f"结果文件处理失败：{exc}")
                        return
                    await asyncio.sleep(max(3.0, self.settings.job_poll_seconds))
                    continue
                except Exception:
                    logger.exception("result finalization failed: %s", job_id)
                    finalize_failures += 1
                    if finalize_failures >= 3:
                        await asyncio.to_thread(self._mark_failed, job_id, "供应商已完成解析，但结果整理失败，请稍后重新提交")
                        return
                    await asyncio.sleep(max(3.0, self.settings.job_poll_seconds))
                    continue
                await asyncio.to_thread(self._mark_succeeded, job_id, summary)
                return

            await asyncio.to_thread(
                self._update_poll_progress,
                job_id,
                min(95, int(result.progress or 20)),
                result.message or "供应商正在处理",
                meta,
            )
            await asyncio.sleep(max(1.0, self.settings.job_poll_seconds))


_runner: JobRunner | None = None


def get_job_runner() -> JobRunner:
    global _runner
    if _runner is None:
        _runner = JobRunner(get_settings())
    return _runner
