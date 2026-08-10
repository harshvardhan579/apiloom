from dataclasses import dataclass
from typing import Callable

import httpx
from tenacity import AsyncRetrying, RetryCallState, retry_if_exception, stop_after_attempt, wait_exponential


@dataclass(frozen=True)
class RetryEvent:
    attempt_number: int
    reason: str
    next_wait_seconds: float


class RetryableHTTPStatus(RuntimeError):
    def __init__(self, status_code: int, response_body: str) -> None:
        self.status_code = status_code
        self.response_body = response_body
        super().__init__(f"retryable HTTP status {status_code}")


def is_retryable_exception(exc: BaseException) -> bool:
    return isinstance(exc, (httpx.TimeoutException, httpx.TransportError, RetryableHTTPStatus))


def make_retrying(
    *,
    max_attempts: int,
    min_wait_seconds: float,
    max_wait_seconds: float,
    before_sleep: Callable[[RetryCallState], None] | None = None,
) -> AsyncRetrying:
    return AsyncRetrying(
        retry=retry_if_exception(is_retryable_exception),
        stop=stop_after_attempt(max_attempts),
        wait=wait_exponential(multiplier=min_wait_seconds, min=min_wait_seconds, max=max_wait_seconds),
        before_sleep=before_sleep,
        reraise=True,
    )
