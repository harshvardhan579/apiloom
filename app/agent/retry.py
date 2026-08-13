from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

import httpx
from tenacity import AsyncRetrying, RetryCallState, retry_if_exception, stop_after_attempt
from tenacity.wait import wait_base


SAFE_RETRY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True)
class RetryEvent:
    attempt_number: int
    reason: str
    next_wait_seconds: float


@dataclass(frozen=True)
class RetryPolicy:
    method: str
    max_attempts: int
    retry_enabled: bool
    mutation_retry_enabled: bool
    idempotency_protected: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "method": self.method,
            "max_attempts": self.max_attempts,
            "retry_enabled": self.retry_enabled,
            "mutation_retry_enabled": self.mutation_retry_enabled,
            "idempotency_protected": self.idempotency_protected,
        }


class RetryableHTTPStatus(RuntimeError):
    def __init__(
        self,
        status_code: int,
        response_body: str,
        retry_after_seconds: float | None = None,
    ) -> None:
        self.status_code = status_code
        self.response_body = response_body
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"retryable HTTP status {status_code}")


def has_idempotency_key(headers: dict[str, object]) -> bool:
    return any(
        name.lower() == "idempotency-key" and bool(str(value).strip())
        for name, value in headers.items()
    )


def build_retry_policy(
    *,
    method: str,
    headers: dict[str, object],
    max_attempts: int,
    allow_mutation_retry: bool = False,
    idempotent: bool = False,
) -> RetryPolicy:
    normalized_method = method.upper()
    safe = normalized_method in SAFE_RETRY_METHODS
    idempotency_protected = bool(idempotent or has_idempotency_key(headers))
    mutation_retry_enabled = bool(
        normalized_method in MUTATING_METHODS
        and allow_mutation_retry
        and idempotency_protected
    )
    enabled = safe or mutation_retry_enabled
    return RetryPolicy(
        method=normalized_method,
        max_attempts=max(1, max_attempts if enabled else 1),
        retry_enabled=enabled,
        mutation_retry_enabled=mutation_retry_enabled,
        idempotency_protected=idempotency_protected,
    )


def parse_retry_after(
    value: str | None,
    *,
    now: datetime | None = None,
    max_delay_seconds: float,
) -> float | None:
    """Parse Retry-After delta seconds or an HTTP date and apply the configured cap."""

    if value is None:
        return None
    raw = value.strip()
    if not raw:
        return None
    delay: float
    try:
        delay = float(raw)
    except ValueError:
        try:
            target = parsedate_to_datetime(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        current = now or datetime.now(timezone.utc)
        delay = (target - current).total_seconds()
    if delay < 0:
        delay = 0.0
    return min(delay, max(0.0, max_delay_seconds))


def is_retryable_exception(exc: BaseException) -> bool:
    return isinstance(exc, (httpx.TimeoutException, httpx.TransportError, RetryableHTTPStatus))


class _WaitRetryAfterOrExponential(wait_base):
    def __init__(self, min_wait_seconds: float, max_wait_seconds: float) -> None:
        self.min_wait_seconds = max(0.0, min_wait_seconds)
        self.max_wait_seconds = max(0.0, max_wait_seconds)

    def __call__(self, retry_state: RetryCallState) -> float:
        exception = retry_state.outcome.exception() if retry_state.outcome else None
        if isinstance(exception, RetryableHTTPStatus) and exception.retry_after_seconds is not None:
            return min(exception.retry_after_seconds, self.max_wait_seconds)
        exponential = self.min_wait_seconds * (2 ** max(0, retry_state.attempt_number - 1))
        return min(exponential, self.max_wait_seconds)


def make_retrying(
    *,
    max_attempts: int,
    min_wait_seconds: float,
    max_wait_seconds: float,
    before_sleep: Callable[[RetryCallState], None] | None = None,
) -> AsyncRetrying:
    """Compatibility helper for callers that do not need cooperative sleep."""

    return AsyncRetrying(
        retry=retry_if_exception(is_retryable_exception),
        stop=stop_after_attempt(max(1, max_attempts)),
        wait=_WaitRetryAfterOrExponential(min_wait_seconds, max_wait_seconds),
        before_sleep=before_sleep,
        reraise=True,
    )


def retry_wait_seconds(
    *,
    attempt_number: int,
    min_wait_seconds: float,
    max_wait_seconds: float,
    retry_after_seconds: float | None = None,
) -> float:
    if retry_after_seconds is not None:
        return min(max(0.0, retry_after_seconds), max(0.0, max_wait_seconds))
    exponential = max(0.0, min_wait_seconds) * (2 ** max(0, attempt_number - 1))
    return min(exponential, max(0.0, max_wait_seconds))
