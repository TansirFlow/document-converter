from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


class ProviderError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.status_code = status_code


@dataclass
class SubmissionResult:
    provider_job_id: str
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class PollResult:
    state: Literal["queued", "running", "succeeded", "failed"]
    progress: int = 0
    message: str = ""
    result_url: str | None = None
    result_kind: str | None = None
    error: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
