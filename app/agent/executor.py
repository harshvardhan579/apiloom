import asyncio
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Protocol
from uuid import UUID
from urllib.parse import quote, urlsplit, urlunsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import select

from app.agent.planner import (
    AssertionOperator,
    HTTPMethod,
    JsonScalar,
    PlannedStep,
    StepAssertion,
    WorkflowPlan,
)
from app.agent.retry import (
    MUTATING_METHODS,
    RETRYABLE_STATUS_CODES,
    RetryEvent,
    RetryPolicy,
    build_retry_policy,
    parse_retry_after,
    retry_wait_seconds,
)
from app.core.config import Settings
from app.core.crypto import request_origin
from app.db.models import (
    AssertionResult,
    AuditLevel,
    AuditLog,
    ExecutionStep,
    Workflow,
    WorkflowResult,
    WorkflowStatus,
    utc_now,
)


INTERPOLATION_PATTERN = re.compile(r"\{\{\s*step_(\d+)\.output((?:\.[A-Za-z0-9_-]+)*)\s*\}\}")
INPUT_INTERPOLATION_PATTERN = re.compile(r"\{\{\s*input\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
ANY_INTERPOLATION_PATTERN = re.compile(
    r"\{\{\s*(?:input\.[A-Za-z_][A-Za-z0-9_]*|"
    r"step_\d+\.output(?:\.[A-Za-z0-9_-]+)*)\s*\}\}"
)
SENSITIVE_HEADER_NAMES = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "cookie",
        "set-cookie",
    }
)
SENSITIVE_HEADER_PATTERN = re.compile(
    r"(?:authorization|api[-_]?key|token|secret|cookie|credential)", re.IGNORECASE
)
REDACTED_HEADER_VALUE = "[REDACTED]"
_MISSING = object()


def redact_secret_values(value: Any, secret_values: set[str]) -> Any:
    """Recursively remove injected credential values from persisted upstream data."""

    if isinstance(value, dict):
        return {key: redact_secret_values(item, secret_values) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_secret_values(item, secret_values) for item in value]
    if isinstance(value, str):
        redacted = value
        for secret in secret_values:
            if secret:
                redacted = redacted.replace(secret, REDACTED_HEADER_VALUE)
        return redacted
    return value


class InterpolationError(ValueError):
    """Raised when a step references unavailable output or produces an invalid request."""


class AssertionFailure(RuntimeError):
    """Raised after assertion results have been persisted for a successful HTTP response."""


class WorkflowCancelled(RuntimeError):
    """Raised at cooperative cancellation checkpoints."""


class WorkflowDeadlineExceeded(RuntimeError):
    """Raised when a workflow exceeds its configured total runtime."""


class OutboundPolicyProtocol(Protocol):
    def validate_url_template(self, url: str) -> None: ...

    def validate_headers(self, headers: Mapping[str, Any]) -> Mapping[str, str] | None: ...

    async def validate_url(self, url: str) -> Any: ...


@dataclass
class RequestFailure(RuntimeError):
    message: str
    response_status: int | None = None
    output_data: dict[str, Any] | None = None
    retry_events: list[RetryEvent] | None = None
    attempt_count: int = 0
    outcome: str | None = None

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True)
class AssertionEvaluation:
    expected: JsonScalar
    actual: Any
    passed: bool
    message: str


def _lookup_output(token: re.Match[str], outputs: dict[int, dict[str, Any]]) -> Any:
    step_number = int(token.group(1))
    path = [part for part in token.group(2).split(".") if part]
    if step_number not in outputs:
        raise InterpolationError(f"step_{step_number} output is not available")
    current: Any = outputs[step_number]
    for part in path:
        if isinstance(current, dict) and part in current:
            current = current[part]
            continue
        if isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
            continue
        else:
            dotted = ".".join(path)
            raise InterpolationError(f"step_{step_number}.output.{dotted} does not exist")
    return current


def _lookup_input(token: re.Match[str], run_inputs: Mapping[str, JsonScalar]) -> JsonScalar:
    name = token.group(1)
    if name not in run_inputs:
        raise InterpolationError(f"input.{name} is not available")
    return run_inputs[name]


def interpolate(
    value: Any,
    outputs: dict[int, dict[str, Any]],
    run_inputs: Mapping[str, JsonScalar] | None = None,
) -> Any:
    """Recursively interpolate inputs and outputs, preserving whole-token scalar types."""

    inputs = run_inputs or {}

    if isinstance(value, dict):
        return {key: interpolate(item, outputs, inputs) for key, item in value.items()}
    if isinstance(value, list):
        return [interpolate(item, outputs, inputs) for item in value]
    if not isinstance(value, str):
        return value

    full_input_match = INPUT_INTERPOLATION_PATTERN.fullmatch(value)
    if full_input_match:
        return _lookup_input(full_input_match, inputs)

    full_match = INTERPOLATION_PATTERN.fullmatch(value)
    if full_match:
        return _lookup_output(full_match, outputs)

    with_inputs = INPUT_INTERPOLATION_PATTERN.sub(
        lambda match: str(_lookup_input(match, inputs)),
        value,
    )
    return INTERPOLATION_PATTERN.sub(
        lambda match: str(_lookup_output(match, outputs)),
        with_inputs,
    )


def interpolate_url_inputs(template: str, run_inputs: Mapping[str, JsonScalar]) -> str:
    """Encode each input as a path/query component before request execution."""

    parsed = urlsplit(template)

    def replace_component(value: str) -> str:
        return INPUT_INTERPOLATION_PATTERN.sub(
            lambda match: quote(
                ""
                if _lookup_input(match, run_inputs) is None
                else str(_lookup_input(match, run_inputs)).lower()
                if isinstance(_lookup_input(match, run_inputs), bool)
                else str(_lookup_input(match, run_inputs)),
                safe="",
            ),
            value,
        )

    return urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            replace_component(parsed.path),
            replace_component(parsed.query),
            parsed.fragment,
        )
    )


def interpolation_references(value: Any) -> list[str]:
    """Return unique interpolation tokens in deterministic discovery order."""

    serialized = json.dumps(value, separators=(",", ":"), default=str)
    return list(
        dict.fromkeys(match.group(0) for match in ANY_INTERPOLATION_PATTERN.finditer(serialized))
    )


def validate_request_url(url: str) -> None:
    try:
        request_origin(url)
    except ValueError as exc:
        raise InterpolationError(str(exc)) from exc


def redact_headers(
    headers: Mapping[str, Any],
    additional_sensitive_names: set[str] | frozenset[str] | None = None,
) -> dict[str, Any]:
    """Return a persistence-safe copy of request headers."""

    additional = {name.lower() for name in (additional_sensitive_names or set())}
    return {
        str(name): (
            REDACTED_HEADER_VALUE
            if (
                str(name).lower() in SENSITIVE_HEADER_NAMES
                or str(name).lower() in additional
                or SENSITIVE_HEADER_PATTERN.search(str(name))
            )
            else value
        )
        for name, value in headers.items()
    }


def _lookup_assertion_path(data: Any, path: str) -> Any:
    normalized = path[2:] if path.startswith("$.") else path
    current = data
    for part in normalized.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
            continue
        if isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
            continue
        return _MISSING
    return current


def _render_assertion_value(value: Any) -> str:
    if value is _MISSING:
        return "a missing value"
    rendered = json.dumps(value, separators=(",", ":"), default=str)
    return rendered if len(rendered) <= 160 else rendered[:157] + "..."


def _strict_equals(actual: Any, expected: Any) -> bool:
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is type(expected) and actual == expected
    return actual == expected


def evaluate_assertion(
    assertion: StepAssertion,
    response_data: dict[str, Any],
    outputs: dict[int, dict[str, Any]],
    run_inputs: Mapping[str, JsonScalar] | None = None,
) -> AssertionEvaluation:
    """Evaluate one assertion against normalized JSON without arbitrary expressions."""

    actual = _lookup_assertion_path(response_data, assertion.path)
    expected = (
        None
        if assertion.operator == AssertionOperator.EXISTS
        else interpolate(assertion.expected, outputs, run_inputs)
    )
    present = actual is not _MISSING
    passed = False

    if assertion.operator == AssertionOperator.EXISTS:
        passed = present
    elif assertion.operator == AssertionOperator.EQUALS:
        passed = present and _strict_equals(actual, expected)
    elif assertion.operator == AssertionOperator.NOT_EQUALS:
        passed = present and not _strict_equals(actual, expected)
    elif assertion.operator == AssertionOperator.CONTAINS:
        if present and isinstance(actual, str) and isinstance(expected, str):
            passed = expected in actual
        elif present and isinstance(actual, (list, tuple)):
            passed = expected in actual
        elif present and isinstance(actual, dict) and isinstance(expected, str):
            passed = expected in actual
    else:
        comparable_actual = isinstance(actual, (int, float)) and not isinstance(actual, bool)
        comparable_expected = isinstance(expected, (int, float)) and not isinstance(expected, bool)
        if present and comparable_actual and comparable_expected:
            if assertion.operator == AssertionOperator.GT:
                passed = actual > expected
            elif assertion.operator == AssertionOperator.GTE:
                passed = actual >= expected
            elif assertion.operator == AssertionOperator.LT:
                passed = actual < expected
            elif assertion.operator == AssertionOperator.LTE:
                passed = actual <= expected

    operator_phrase = {
        AssertionOperator.EQUALS: "equal",
        AssertionOperator.NOT_EQUALS: "not equal",
        AssertionOperator.CONTAINS: "contain",
        AssertionOperator.GT: "be greater than",
        AssertionOperator.GTE: "be greater than or equal to",
        AssertionOperator.LT: "be less than",
        AssertionOperator.LTE: "be less than or equal to",
    }
    expectation = (
        f"{assertion.path} to exist"
        if assertion.operator == AssertionOperator.EXISTS
        else (
            f"{assertion.path} to {operator_phrase[assertion.operator]} "
            f"{_render_assertion_value(expected)}"
        )
    )
    if passed:
        message = assertion.description or f"Expected {expectation}"
    else:
        message = f"Expected {expectation}; got {_render_assertion_value(actual)}"
    return AssertionEvaluation(
        expected=expected,
        actual={"missing": True} if actual is _MISSING else actual,
        passed=passed,
        message=message,
    )


async def _persist_workflow_result(
    session: AsyncSession,
    workflow_id: UUID,
    output_data: dict[str, Any],
) -> None:
    existing = await session.get(WorkflowResult, workflow_id)
    if existing is None:
        session.add(WorkflowResult(workflow_id=workflow_id, output_data=output_data))
    else:
        existing.output_data = output_data
        existing.created_at = utc_now()
        session.add(existing)


def _concise_failure(error: str, step_order: int, message: str) -> dict[str, Any]:
    normalized = " ".join(message.split())
    return {
        "error": error,
        "failed_step": step_order,
        "message": normalized[:500],
    }


_WORKFLOW_SEMAPHORES: dict[tuple[int, int], asyncio.Semaphore] = {}


def _workflow_semaphore(limit: int) -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    key = (id(loop), max(1, limit))
    semaphore = _WORKFLOW_SEMAPHORES.get(key)
    if semaphore is None:
        semaphore = asyncio.Semaphore(key[1])
        _WORKFLOW_SEMAPHORES[key] = semaphore
    return semaphore


def _status_value(status: Any) -> str:
    return str(getattr(status, "value", status))


def _bounded_message(settings: Settings, message: str) -> str:
    limit = max(1, int(getattr(settings, "max_audit_message_length", 500)))
    normalized = " ".join(message.split())
    return normalized[:limit]


def _bounded_error_body(settings: Settings, body: str) -> str:
    limit = max(1, int(getattr(settings, "max_audit_message_length", 500)))
    return body[:limit]


def _decoded_response_headers(
    upstream_headers: httpx.Headers,
    decoded_body_length: int,
) -> httpx.Headers:
    """Normalize upstream headers for a fully buffered, decoded response body."""

    stripped_headers = {"content-encoding", "transfer-encoding", "content-length"}
    headers = httpx.Headers(
        (name, value)
        for name, value in upstream_headers.multi_items()
        if name.lower() not in stripped_headers
    )
    headers["Content-Length"] = str(decoded_body_length)
    return headers


def _is_ambiguous_mutation_error(method: str, exc: httpx.RequestError) -> bool:
    if method.upper() not in MUTATING_METHODS:
        return False
    # Connect/pool failures occur before an HTTP request can be transmitted. Read/write
    # failures and protocol disconnects do not provide enough evidence to claim failure.
    return not isinstance(
        exc,
        (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout),
    )


class WorkflowExecutor:
    """Executes planned HTTP steps and persists every state transition."""

    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        client: httpx.AsyncClient,
        outbound_policy: OutboundPolicyProtocol | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.client = client
        self.outbound_policy = outbound_policy

    async def _is_cancelled(self, workflow_id: UUID) -> bool:
        async with self.session_factory() as session:
            workflow = await session.get(Workflow, workflow_id)
            if workflow is None:
                return True
            return bool(
                getattr(workflow, "cancellation_requested_at", None)
                or _status_value(workflow.status) in {"CANCELLING", "CANCELLED"}
            )

    async def _raise_if_cancelled(self, workflow_id: UUID) -> None:
        if await self._is_cancelled(workflow_id):
            raise WorkflowCancelled("workflow cancellation was requested")

    async def _persist_attempt(
        self,
        workflow_id: UUID,
        step_id: UUID,
        attempt_number: int,
        event: RetryEvent | None = None,
    ) -> None:
        """Commit attempt/heartbeat state before sleeping or issuing another request."""

        async with self.session_factory() as session:
            workflow = await session.get(Workflow, workflow_id)
            step = await session.get(ExecutionStep, step_id)
            if workflow is None or step is None:
                raise WorkflowCancelled("workflow was removed during execution")
            step.attempt_count = attempt_number
            workflow.last_heartbeat_at = utc_now()
            workflow.updated_at = workflow.last_heartbeat_at
            session.add_all([workflow, step])
            if event is not None:
                session.add(
                    AuditLog(
                        workflow_id=workflow_id,
                        step_id=step_id,
                        level=AuditLevel.WARN,
                        message=_bounded_message(
                            self.settings,
                            f"Step {step.step_order} retry after attempt "
                            f"{event.attempt_number}: {event.reason}; "
                            f"waiting {event.next_wait_seconds:.3f}s",
                        ),
                    )
                )
            await session.commit()

    async def _sleep_with_cancellation(
        self,
        workflow_id: UUID,
        delay_seconds: float,
    ) -> None:
        remaining = max(0.0, delay_seconds)
        await self._raise_if_cancelled(workflow_id)
        while remaining > 0:
            interval = min(remaining, 0.05)
            await asyncio.sleep(interval)
            remaining -= interval
            await self._raise_if_cancelled(workflow_id)

    async def _send_bounded_request(
        self,
        method: str,
        url: str,
        headers: dict[str, Any],
        payload: dict[str, Any],
    ) -> httpx.Response:
        payload_bytes = (
            json.dumps(
                payload,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
            if payload
            else b""
        )
        request_limit = max(0, int(self.settings.max_request_body_bytes))
        if len(payload_bytes) > request_limit:
            raise RequestFailure(
                f"request body exceeds {request_limit} bytes",
                output_data={"error": "request body too large", "limit_bytes": request_limit},
            )

        response_limit = max(0, int(self.settings.max_upstream_response_bytes))
        timeout = httpx.Timeout(self.settings.http_timeout_seconds)
        async with self.client.stream(
            method,
            url,
            headers={str(key): str(value) for key, value in headers.items()},
            json=payload if payload else None,
            timeout=timeout,
            follow_redirects=False,
        ) as upstream:
            chunks: list[bytes] = []
            total = 0
            async for chunk in upstream.aiter_bytes():
                total += len(chunk)
                if total > response_limit:
                    raise RequestFailure(
                        f"upstream response exceeds {response_limit} bytes",
                        response_status=upstream.status_code,
                        output_data={
                            "error": "upstream response too large",
                            "limit_bytes": response_limit,
                        },
                    )
                chunks.append(chunk)
            body = b"".join(chunks)
            return httpx.Response(
                upstream.status_code,
                headers=_decoded_response_headers(upstream.headers, len(body)),
                content=body,
                request=upstream.request,
                extensions=upstream.extensions,
            )

    async def _request(
        self,
        workflow_id: UUID,
        step_id: UUID,
        method: str,
        url: str,
        headers: dict[str, Any],
        payload: dict[str, Any],
        retry_policy: RetryPolicy,
    ) -> tuple[httpx.Response, list[RetryEvent], int]:
        retry_events: list[RetryEvent] = []
        for attempt_number in range(1, retry_policy.max_attempts + 1):
            await self._raise_if_cancelled(workflow_id)
            if self.outbound_policy is not None:
                await self.outbound_policy.validate_url(url)
            await self._persist_attempt(workflow_id, step_id, attempt_number)
            try:
                try:
                    response = await self._send_bounded_request(method, url, headers, payload)
                except asyncio.CancelledError as exc:
                    if method.upper() not in MUTATING_METHODS:
                        raise
                    raise RequestFailure(
                        "mutation result is unknown because execution was interrupted "
                        "while the request was in flight",
                        output_data={"error": "unknown outcome"},
                        retry_events=retry_events,
                        attempt_count=attempt_number,
                        outcome="UNKNOWN_OUTCOME",
                    ) from exc
                if response.status_code in RETRYABLE_STATUS_CODES:
                    can_retry = (
                        retry_policy.retry_enabled and attempt_number < retry_policy.max_attempts
                    )
                    if can_retry:
                        retry_after = parse_retry_after(
                            response.headers.get("Retry-After"),
                            max_delay_seconds=self.settings.retry_max_wait_seconds,
                        )
                        wait_seconds = retry_wait_seconds(
                            attempt_number=attempt_number,
                            min_wait_seconds=self.settings.retry_min_wait_seconds,
                            max_wait_seconds=self.settings.retry_max_wait_seconds,
                            retry_after_seconds=retry_after,
                        )
                        event = RetryEvent(
                            attempt_number=attempt_number,
                            reason=f"retryable HTTP status {response.status_code}",
                            next_wait_seconds=wait_seconds,
                        )
                        retry_events.append(event)
                        await self._persist_attempt(workflow_id, step_id, attempt_number, event)
                        await self._sleep_with_cancellation(workflow_id, wait_seconds)
                        continue
                    raise RequestFailure(
                        (
                            f"request failed after retries with HTTP {response.status_code}"
                            if retry_policy.retry_enabled
                            else f"request failed with HTTP {response.status_code}"
                        ),
                        response_status=response.status_code,
                        output_data={
                            "error": "upstream failure",
                            "raw_body": _bounded_error_body(self.settings, response.text),
                        },
                        retry_events=retry_events,
                        attempt_count=attempt_number,
                    )
                if 300 <= response.status_code < 400:
                    raise RequestFailure(
                        "upstream redirect was rejected; redirects are disabled",
                        response_status=response.status_code,
                        output_data={"error": "upstream redirect rejected"},
                        retry_events=retry_events,
                        attempt_count=attempt_number,
                    )
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    raise RequestFailure(
                        f"request failed with HTTP {response.status_code}",
                        response_status=response.status_code,
                        output_data={
                            "error": "HTTP error",
                            "raw_body": _bounded_error_body(self.settings, response.text),
                        },
                        retry_events=retry_events,
                        attempt_count=attempt_number,
                    ) from exc
                return response, retry_events, attempt_number
            except WorkflowCancelled:
                raise
            except RequestFailure as exc:
                if exc.attempt_count == 0:
                    exc.attempt_count = attempt_number
                raise
            except httpx.RequestError as exc:
                can_retry = (
                    retry_policy.retry_enabled and attempt_number < retry_policy.max_attempts
                )
                if can_retry:
                    wait_seconds = retry_wait_seconds(
                        attempt_number=attempt_number,
                        min_wait_seconds=self.settings.retry_min_wait_seconds,
                        max_wait_seconds=self.settings.retry_max_wait_seconds,
                    )
                    event = RetryEvent(
                        attempt_number=attempt_number,
                        reason=type(exc).__name__,
                        next_wait_seconds=wait_seconds,
                    )
                    retry_events.append(event)
                    await self._persist_attempt(workflow_id, step_id, attempt_number, event)
                    await self._sleep_with_cancellation(workflow_id, wait_seconds)
                    continue
                unknown_outcome = _is_ambiguous_mutation_error(method, exc)
                raise RequestFailure(
                    (
                        "mutation result is unknown because the connection failed after "
                        "request transmission may have begun"
                        if unknown_outcome
                        else f"request failed after {attempt_number} attempt(s)"
                    ),
                    output_data={
                        "error": "unknown outcome" if unknown_outcome else "request failed"
                    },
                    retry_events=retry_events,
                    attempt_count=attempt_number,
                    outcome="UNKNOWN_OUTCOME" if unknown_outcome else "FAILED",
                ) from exc
        raise RequestFailure("request retry loop ended unexpectedly", retry_events=retry_events)

    @staticmethod
    def _method_value(step: PlannedStep) -> str:
        return step.method.value if isinstance(step.method, HTTPMethod) else str(step.method)

    async def execute(
        self,
        workflow_id: UUID,
        plan: WorkflowPlan,
        run_inputs: Mapping[str, JsonScalar] | None = None,
        origin_headers: Mapping[str, Mapping[str, str]] | None = None,
    ) -> None:
        """Run a workflow under the process concurrency and total deadline limits."""

        # Input validation happens before changing persisted workflow state.
        resolved_inputs = plan.resolve_inputs(run_inputs)
        deadline = max(0.001, float(self.settings.workflow_deadline_seconds))
        semaphore = _workflow_semaphore(int(self.settings.max_concurrent_workflows))
        acquired = False
        try:
            async with asyncio.timeout(deadline):
                while not acquired:
                    await self._raise_if_cancelled(workflow_id)
                    try:
                        await asyncio.wait_for(semaphore.acquire(), timeout=0.05)
                        acquired = True
                    except TimeoutError:
                        continue
                await self._execute_workflow(
                    workflow_id,
                    plan,
                    resolved_inputs,
                    origin_headers,
                )
        except WorkflowCancelled as exc:
            await self._finish_interrupted(
                workflow_id,
                status_name="CANCELLED",
                error="cancelled",
                message=str(exc),
            )
        except TimeoutError:
            await self._finish_interrupted(
                workflow_id,
                status_name="INTERRUPTED",
                error="workflow_deadline_exceeded",
                message=f"workflow exceeded the {deadline:.3f}s total deadline",
            )
        except Exception as exc:
            await self._finish_interrupted(
                workflow_id,
                status_name="FAILED",
                error="execution_failed",
                message=f"workflow execution failed: {exc}",
            )
        finally:
            if acquired:
                semaphore.release()

    async def _finish_interrupted(
        self,
        workflow_id: UUID,
        *,
        status_name: str,
        error: str,
        message: str,
    ) -> None:
        async with self.session_factory() as session:
            workflow = await session.get(Workflow, workflow_id)
            if workflow is None:
                return
            workflow.status = WorkflowStatus(status_name)
            workflow.updated_at = utc_now()
            workflow.last_heartbeat_at = workflow.updated_at
            session.add(workflow)
            active_step = (
                await session.execute(
                    select(ExecutionStep)
                    .where(ExecutionStep.workflow_id == workflow_id)
                    .order_by(ExecutionStep.step_order.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if active_step is not None and active_step.outcome is None:
                active_step.outcome = status_name
                session.add(active_step)
            await _persist_workflow_result(
                session,
                workflow_id,
                {"error": error, "message": _bounded_message(self.settings, message)},
            )
            session.add(
                AuditLog(
                    workflow_id=workflow_id,
                    level=AuditLevel.WARN,
                    message=_bounded_message(self.settings, message),
                )
            )
            await session.commit()

    async def _execute_workflow(
        self,
        workflow_id: UUID,
        plan: WorkflowPlan,
        resolved_inputs: Mapping[str, JsonScalar],
        origin_headers: Mapping[str, Mapping[str, str]] | None = None,
    ) -> None:
        resolved_origin_headers: dict[str, dict[str, str]] = {}
        for origin, headers in (origin_headers or {}).items():
            canonical_origin = request_origin(origin)
            if canonical_origin in resolved_origin_headers:
                raise InterpolationError(
                    f"multiple connection header sets target origin {canonical_origin}"
                )
            resolved_origin_headers[canonical_origin] = {
                str(name): str(value) for name, value in headers.items()
            }

        async with self.session_factory() as session:
            workflow = await session.get(Workflow, workflow_id)
            if workflow is None:
                return

            workflow.status = WorkflowStatus.RUNNING
            workflow.updated_at = utc_now()
            workflow.last_heartbeat_at = workflow.updated_at
            session.add(AuditLog(workflow_id=workflow_id, message="Workflow execution started"))
            await session.commit()

            outputs: dict[int, dict[str, Any]] = {}
            for planned_step in plan.steps:
                await self._raise_if_cancelled(workflow_id)
                if self.outbound_policy is not None:
                    self.outbound_policy.validate_url_template(planned_step.url)
                    self.outbound_policy.validate_headers(planned_step.headers)
                step = ExecutionStep(
                    workflow_id=workflow_id,
                    step_order=planned_step.step_order,
                    method=self._method_value(planned_step),
                    url=planned_step.url,
                    headers=redact_headers(planned_step.headers),
                    payload=dict(planned_step.payload),
                    retry_policy={},
                )
                session.add(step)
                await session.flush()
                session.add(
                    AuditLog(
                        workflow_id=workflow_id,
                        step_id=step.id,
                        message=_bounded_message(
                            self.settings,
                            f"Step {step.step_order} started: {planned_step.description}",
                        ),
                    )
                )
                await session.commit()

                try:
                    references = interpolation_references(
                        {
                            "url": planned_step.url,
                            "headers": planned_step.headers,
                            "payload": planned_step.payload,
                        }
                    )
                    input_resolved_url = interpolate_url_inputs(planned_step.url, resolved_inputs)
                    step.url = interpolate(input_resolved_url, outputs, resolved_inputs)
                    resolved_plan_headers = interpolate(
                        planned_step.headers, outputs, resolved_inputs
                    )
                    step.payload = interpolate(planned_step.payload, outputs, resolved_inputs)
                    validate_request_url(step.url)
                    step_origin = request_origin(step.url)
                    injected_headers = resolved_origin_headers.get(step_origin, {})
                    persistence_headers = {
                        **resolved_plan_headers,
                        **{name: REDACTED_HEADER_VALUE for name in injected_headers},
                    }
                    step.headers = redact_headers(
                        persistence_headers,
                        additional_sensitive_names=set(injected_headers),
                    )
                    outbound_headers = {**resolved_plan_headers, **injected_headers}
                    injected_secret_values = {
                        str(value) for value in injected_headers.values() if value
                    }
                    if self.outbound_policy is not None:
                        self.outbound_policy.validate_headers(outbound_headers)
                    retry_policy = build_retry_policy(
                        method=step.method,
                        headers=outbound_headers,
                        max_attempts=self.settings.max_retry_attempts,
                        allow_mutation_retry=planned_step.allow_mutation_retry,
                        idempotent=planned_step.idempotent,
                    )
                    step.retry_policy = retry_policy.as_dict()
                    session.add(step)
                    if references:
                        session.add(
                            AuditLog(
                                workflow_id=workflow_id,
                                step_id=step.id,
                                message=_bounded_message(
                                    self.settings,
                                    f"Step {step.step_order} interpolated variables: "
                                    + ", ".join(references),
                                ),
                            )
                        )
                    # Persist the final request envelope before network I/O so
                    # the frontend can inspect an actively running step.
                    await session.commit()
                    await self._raise_if_cancelled(workflow_id)
                    response, retry_events, attempt_count = await self._request(
                        workflow_id,
                        step.id,
                        step.method,
                        step.url,
                        outbound_headers,
                        step.payload,
                        retry_policy,
                    )
                    step.attempt_count = attempt_count
                    step.outcome = "SUCCEEDED"
                    step.response_status = response.status_code
                    try:
                        response_data = response.json()
                    except (json.JSONDecodeError, ValueError) as exc:
                        raise RequestFailure(
                            f"step returned malformed JSON: {exc}",
                            response_status=response.status_code,
                            output_data={
                                "error": "malformed JSON",
                                "raw_body": _bounded_error_body(self.settings, response.text),
                            },
                            retry_events=retry_events,
                            attempt_count=attempt_count,
                        ) from exc
                    if isinstance(response_data, list):
                        response_data = {"items": response_data, "count": len(response_data)}
                        session.add(
                            AuditLog(
                                workflow_id=workflow_id,
                                step_id=step.id,
                                message=(
                                    f"Step {step.step_order} normalized array response "
                                    "into output.items"
                                ),
                            )
                        )
                    elif not isinstance(response_data, dict):
                        raise RequestFailure(
                            "step response JSON must be an object or array",
                            response_status=response.status_code,
                            output_data={
                                "error": "JSON response was not an object or array",
                                "value": response_data,
                            },
                            retry_events=retry_events,
                            attempt_count=attempt_count,
                        )
                    response_data = redact_secret_values(response_data, injected_secret_values)
                    step.output_data = response_data
                    outputs[step.step_order] = response_data
                    session.add(step)

                    failed_evaluations: list[AssertionEvaluation] = []
                    for assertion_order, assertion in enumerate(planned_step.assertions, start=1):
                        evaluation = evaluate_assertion(
                            assertion,
                            response_data,
                            outputs,
                            resolved_inputs,
                        )
                        session.add(
                            AssertionResult(
                                workflow_id=workflow_id,
                                step_id=step.id,
                                assertion_order=assertion_order,
                                path=assertion.path,
                                operator=assertion.operator.value,
                                expected=evaluation.expected,
                                actual=evaluation.actual,
                                passed=evaluation.passed,
                                message=evaluation.message,
                            )
                        )
                        session.add(
                            AuditLog(
                                workflow_id=workflow_id,
                                step_id=step.id,
                                level=(AuditLevel.INFO if evaluation.passed else AuditLevel.ERROR),
                                message=_bounded_message(
                                    self.settings,
                                    (
                                        f"Assertion {assertion_order} passed: "
                                        if evaluation.passed
                                        else f"Assertion {assertion_order} failed: "
                                    )
                                    + evaluation.message,
                                ),
                            )
                        )
                        if not evaluation.passed:
                            failed_evaluations.append(evaluation)

                    if failed_evaluations:
                        raise AssertionFailure(failed_evaluations[0].message)

                    session.add(
                        AuditLog(
                            workflow_id=workflow_id,
                            step_id=step.id,
                            message=(
                                f"Step {step.step_order} completed with HTTP {response.status_code}"
                            ),
                        )
                    )
                    await session.commit()
                    await self._raise_if_cancelled(workflow_id)
                except WorkflowCancelled:
                    raise
                except Exception as exc:
                    # Per-step failures are terminal but do not escape the worker.
                    if isinstance(exc, RequestFailure):
                        step.response_status = exc.response_status
                        step.output_data = redact_secret_values(
                            exc.output_data or {"error": str(exc)},
                            injected_secret_values
                            if "injected_secret_values" in locals()
                            else set(),
                        )
                        step.attempt_count = exc.attempt_count
                        step.outcome = exc.outcome or "FAILED"
                    elif not isinstance(exc, AssertionFailure):
                        step.output_data = {"error": _bounded_message(self.settings, str(exc))}
                    workflow.status = (
                        WorkflowStatus.UNKNOWN_OUTCOME
                        if isinstance(exc, RequestFailure) and exc.outcome == "UNKNOWN_OUTCOME"
                        else WorkflowStatus.FAILED
                    )
                    workflow.updated_at = utc_now()
                    workflow.last_heartbeat_at = workflow.updated_at
                    session.add_all([step, workflow])
                    if not isinstance(exc, AssertionFailure):
                        session.add(
                            AuditLog(
                                workflow_id=workflow_id,
                                step_id=step.id,
                                level=AuditLevel.ERROR,
                                message=_bounded_message(
                                    self.settings,
                                    f"Step {step.step_order} failed: {exc}",
                                ),
                            )
                        )
                    if isinstance(exc, AssertionFailure):
                        failure_code = "assertion_failed"
                    elif isinstance(exc, InterpolationError):
                        failure_code = "interpolation_failed"
                    elif isinstance(exc, RequestFailure) and exc.outcome == "UNKNOWN_OUTCOME":
                        failure_code = "unknown_outcome"
                    elif isinstance(exc, RequestFailure):
                        failure_code = "request_failed"
                    else:
                        failure_code = "execution_failed"
                    await _persist_workflow_result(
                        session,
                        workflow_id,
                        _concise_failure(failure_code, step.step_order, str(exc)),
                    )
                    await session.commit()
                    return

            try:
                result_data = (
                    interpolate(plan.output_mapping, outputs, resolved_inputs)
                    if plan.output_mapping
                    else dict(outputs[plan.steps[-1].step_order])
                )
                if not isinstance(result_data, dict):
                    raise InterpolationError(
                        "workflow output mapping must resolve to a JSON object"
                    )
            except Exception as exc:
                workflow.status = WorkflowStatus.FAILED
                workflow.updated_at = utc_now()
                session.add(workflow)
                await _persist_workflow_result(
                    session,
                    workflow_id,
                    _concise_failure(
                        "output_mapping_failed",
                        plan.steps[-1].step_order,
                        str(exc),
                    ),
                )
                session.add(
                    AuditLog(
                        workflow_id=workflow_id,
                        level=AuditLevel.ERROR,
                        message=_bounded_message(
                            self.settings,
                            f"Workflow output mapping failed: {exc}",
                        ),
                    )
                )
                await session.commit()
                return

            workflow.status = WorkflowStatus.COMPLETED
            workflow.updated_at = utc_now()
            workflow.last_heartbeat_at = workflow.updated_at
            session.add(workflow)
            await _persist_workflow_result(session, workflow_id, result_data)
            session.add(AuditLog(workflow_id=workflow_id, message="Workflow completed"))
            await session.commit()


async def get_steps(session: AsyncSession, workflow_id: UUID) -> list[ExecutionStep]:
    result = await session.execute(
        select(ExecutionStep)
        .where(ExecutionStep.workflow_id == workflow_id)
        .order_by(ExecutionStep.step_order)
    )
    return list(result.scalars().all())


async def recover_stale_workflows(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Reconcile abandoned local in-process work after startup.

    The root application should call this once after migrations/database readiness and
    before accepting new workflow submissions.
    """

    return await reconcile_stale_workflows(
        session_factory,
        settings.stale_workflow_seconds,
        settings.max_audit_message_length,
    )


async def reconcile_stale_workflows(
    session_factory: async_sessionmaker[AsyncSession],
    stale_workflow_seconds: int,
    max_audit_message_length: int,
) -> int:
    """Root startup integration contract for stale in-process executions."""

    now = utc_now()
    cutoff = now - timedelta(seconds=stale_workflow_seconds)
    recoverable = {
        WorkflowStatus.PENDING,
        WorkflowStatus.RUNNING,
        WorkflowStatus.CANCELLING,
    }
    recovered = 0
    async with session_factory() as session:
        workflows = list(
            (
                await session.execute(select(Workflow).where(Workflow.status.in_(recoverable)))
            ).scalars()
        )
        for workflow in workflows:
            progress_at = workflow.last_heartbeat_at or workflow.updated_at
            if progress_at.tzinfo is None:
                progress_at = progress_at.replace(tzinfo=now.tzinfo)
            if progress_at > cutoff:
                continue
            workflow.status = WorkflowStatus.INTERRUPTED
            workflow.updated_at = now
            workflow.last_heartbeat_at = now
            session.add(workflow)
            reason = (
                "Workflow was interrupted because this in-process execution was stale "
                "when APILoom started; no further remote requests were made during recovery."
            )[: max(1, max_audit_message_length)]
            await _persist_workflow_result(
                session,
                workflow.id,
                {"error": "startup_recovery", "message": reason},
            )
            session.add(
                AuditLog(
                    workflow_id=workflow.id,
                    level=AuditLevel.ERROR,
                    message=reason,
                )
            )
            recovered += 1
        await session.commit()
    return recovered
