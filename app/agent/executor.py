import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import select
from tenacity import RetryCallState

from app.agent.planner import HTTPMethod, PlannedStep, WorkflowPlan
from app.agent.retry import RetryEvent, RetryableHTTPStatus, make_retrying
from app.core.config import Settings
from app.db.models import AuditLevel, AuditLog, ExecutionStep, Workflow, WorkflowStatus, utc_now


INTERPOLATION_PATTERN = re.compile(r"\{\{\s*step_(\d+)\.output((?:\.[A-Za-z0-9_-]+)*)\s*\}\}")


class InterpolationError(ValueError):
    """Raised when a step references unavailable output or produces an invalid request."""


@dataclass
class RequestFailure(RuntimeError):
    message: str
    response_status: int | None = None
    output_data: dict[str, Any] | None = None
    retry_events: list[RetryEvent] | None = None

    def __str__(self) -> str:
        return self.message


def _lookup_output(token: re.Match[str], outputs: dict[int, dict[str, Any]]) -> Any:
    step_number = int(token.group(1))
    path = [part for part in token.group(2).split(".") if part]
    if step_number not in outputs:
        raise InterpolationError(f"step_{step_number} output is not available")
    current: Any = outputs[step_number]
    for part in path:
        if not isinstance(current, dict) or part not in current:
            dotted = ".".join(path)
            raise InterpolationError(f"step_{step_number}.output.{dotted} does not exist")
        current = current[part]
    return current


def interpolate(value: Any, outputs: dict[int, dict[str, Any]]) -> Any:
    """Recursively interpolate earlier outputs, preserving types for whole-value tokens."""

    if isinstance(value, dict):
        return {key: interpolate(item, outputs) for key, item in value.items()}
    if isinstance(value, list):
        return [interpolate(item, outputs) for item in value]
    if not isinstance(value, str):
        return value

    full_match = INTERPOLATION_PATTERN.fullmatch(value)
    if full_match:
        return _lookup_output(full_match, outputs)

    return INTERPOLATION_PATTERN.sub(
        lambda match: str(_lookup_output(match, outputs)),
        value,
    )


def validate_request_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise InterpolationError("step URL must be an absolute HTTP or HTTPS URL")


class WorkflowExecutor:
    """Executes planned HTTP steps and persists every state transition."""

    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        client: httpx.AsyncClient,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.client = client

    async def _request(
        self,
        method: str,
        url: str,
        headers: dict[str, Any],
        payload: dict[str, Any],
    ) -> tuple[httpx.Response, list[RetryEvent]]:
        retry_events: list[RetryEvent] = []

        def record_retry(state: RetryCallState) -> None:
            exception = state.outcome.exception() if state.outcome else None
            wait_seconds = state.next_action.sleep if state.next_action else 0.0
            retry_events.append(
                RetryEvent(
                    attempt_number=state.attempt_number,
                    reason=str(exception or "unknown transport error"),
                    next_wait_seconds=wait_seconds,
                )
            )

        try:
            async for attempt in make_retrying(
                max_attempts=self.settings.max_retry_attempts,
                min_wait_seconds=self.settings.retry_min_wait_seconds,
                max_wait_seconds=self.settings.retry_max_wait_seconds,
                before_sleep=record_retry,
            ):
                with attempt:
                    response = await self.client.request(
                        method,
                        url,
                        headers={str(key): str(value) for key, value in headers.items()},
                        json=payload if payload else None,
                    )
                    if response.status_code == 429 or response.status_code >= 500:
                        raise RetryableHTTPStatus(response.status_code, response.text)
                    response.raise_for_status()
                    return response, retry_events
        except RetryableHTTPStatus as exc:
            raise RequestFailure(
                f"request failed after retries with HTTP {exc.status_code}",
                response_status=exc.status_code,
                output_data={"error": "upstream failure", "raw_body": exc.response_body},
                retry_events=retry_events,
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise RequestFailure(
                f"request failed with HTTP {exc.response.status_code}",
                response_status=exc.response.status_code,
                output_data={"error": "HTTP error", "raw_body": exc.response.text},
                retry_events=retry_events,
            ) from exc
        except httpx.RequestError as exc:
            raise RequestFailure(
                f"request failed after retries: {exc}",
                retry_events=retry_events,
            ) from exc
        raise RequestFailure("request retry loop ended unexpectedly", retry_events=retry_events)

    @staticmethod
    def _method_value(step: PlannedStep) -> str:
        return step.method.value if isinstance(step.method, HTTPMethod) else str(step.method)

    async def execute(self, workflow_id: UUID, plan: WorkflowPlan) -> None:
        async with self.session_factory() as session:
            workflow = await session.get(Workflow, workflow_id)
            if workflow is None:
                return

            workflow.status = WorkflowStatus.RUNNING
            workflow.updated_at = utc_now()
            session.add(AuditLog(workflow_id=workflow_id, message="Workflow execution started"))
            await session.commit()

            outputs: dict[int, dict[str, Any]] = {}
            for planned_step in plan.steps:
                step = ExecutionStep(
                    workflow_id=workflow_id,
                    step_order=planned_step.step_order,
                    method=self._method_value(planned_step),
                    url=planned_step.url,
                    headers=dict(planned_step.headers),
                    payload=dict(planned_step.payload),
                )
                session.add(step)
                await session.flush()
                session.add(
                    AuditLog(
                        workflow_id=workflow_id,
                        step_id=step.id,
                        message=f"Step {step.step_order} started: {planned_step.description}",
                    )
                )
                await session.commit()

                try:
                    step.url = interpolate(planned_step.url, outputs)
                    step.headers = interpolate(planned_step.headers, outputs)
                    step.payload = interpolate(planned_step.payload, outputs)
                    validate_request_url(step.url)
                    response, retry_events = await self._request(
                        step.method,
                        step.url,
                        step.headers,
                        step.payload,
                    )
                    for event in retry_events:
                        session.add(
                            AuditLog(
                                workflow_id=workflow_id,
                                step_id=step.id,
                                level=AuditLevel.WARN,
                                message=(
                                    f"Step {step.step_order} retry after attempt "
                                    f"{event.attempt_number}: {event.reason}; "
                                    f"waiting {event.next_wait_seconds:.3f}s"
                                ),
                            )
                        )
                    step.response_status = response.status_code
                    try:
                        response_data = response.json()
                    except (json.JSONDecodeError, ValueError) as exc:
                        raise RequestFailure(
                            f"step returned malformed JSON: {exc}",
                            response_status=response.status_code,
                            output_data={"error": "malformed JSON", "raw_body": response.text},
                            retry_events=retry_events,
                        ) from exc
                    if not isinstance(response_data, dict):
                        raise RequestFailure(
                            "step response JSON must be an object",
                            response_status=response.status_code,
                            output_data={"error": "JSON response was not an object", "value": response_data},
                            retry_events=retry_events,
                        )
                    step.output_data = response_data
                    outputs[step.step_order] = response_data
                    session.add(step)
                    session.add(
                        AuditLog(
                            workflow_id=workflow_id,
                            step_id=step.id,
                            message=f"Step {step.step_order} completed with HTTP {response.status_code}",
                        )
                    )
                    await session.commit()
                except Exception as exc:
                    # All per-step failures are terminal for the workflow but never escape the worker.
                    if isinstance(exc, RequestFailure):
                        step.response_status = exc.response_status
                        step.output_data = exc.output_data or {"error": str(exc)}
                        for event in exc.retry_events or []:
                            session.add(
                                AuditLog(
                                    workflow_id=workflow_id,
                                    step_id=step.id,
                                    level=AuditLevel.WARN,
                                    message=(
                                        f"Step {step.step_order} retry after attempt "
                                        f"{event.attempt_number}: {event.reason}; "
                                        f"waiting {event.next_wait_seconds:.3f}s"
                                    ),
                                )
                            )
                    else:
                        step.output_data = {"error": str(exc)}
                    workflow.status = WorkflowStatus.FAILED
                    workflow.updated_at = utc_now()
                    session.add_all([step, workflow])
                    session.add(
                        AuditLog(
                            workflow_id=workflow_id,
                            step_id=step.id,
                            level=AuditLevel.ERROR,
                            message=f"Step {step.step_order} failed: {exc}",
                        )
                    )
                    await session.commit()
                    return

            workflow.status = WorkflowStatus.COMPLETED
            workflow.updated_at = utc_now()
            session.add(workflow)
            session.add(AuditLog(workflow_id=workflow_id, message="Workflow completed"))
            await session.commit()


async def get_steps(session: AsyncSession, workflow_id: UUID) -> list[ExecutionStep]:
    result = await session.execute(
        select(ExecutionStep)
        .where(ExecutionStep.workflow_id == workflow_id)
        .order_by(ExecutionStep.step_order)
    )
    return list(result.scalars().all())
