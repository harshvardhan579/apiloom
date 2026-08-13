"""Shared structural limits applied at planning, persistence, preview, and execution edges."""

import json
from typing import Any

from app.agent.planner import WorkflowPlan
from app.core.config import Settings


class PlanLimitError(ValueError):
    """Raised when a plan exceeds a configured local safety boundary."""


def _nesting_depth(value: Any, current: int = 0) -> int:
    if isinstance(value, dict):
        return max([current, *(_nesting_depth(item, current + 1) for item in value.values())])
    if isinstance(value, list):
        return max([current, *(_nesting_depth(item, current + 1) for item in value)])
    return current


def enforce_plan_limits(plan: WorkflowPlan, settings: Settings) -> None:
    if len(plan.inputs) > settings.max_workflow_inputs:
        raise PlanLimitError(f"plan exceeds maximum of {settings.max_workflow_inputs} inputs")
    if len(plan.steps) > settings.max_workflow_steps:
        raise PlanLimitError(f"plan exceeds maximum of {settings.max_workflow_steps} steps")
    for step in plan.steps:
        if len(step.depends_on) > settings.max_dependency_count:
            raise PlanLimitError(
                f"step {step.step_order} exceeds maximum dependency count of "
                f"{settings.max_dependency_count}"
            )
        if len(step.url.encode("utf-8")) > settings.max_url_length:
            raise PlanLimitError(f"step {step.step_order} URL exceeds configured length limit")
        if len(step.headers) > settings.max_header_count:
            raise PlanLimitError(f"step {step.step_order} has too many headers")
        header_bytes = sum(
            len(str(name).encode("utf-8")) + len(str(value).encode("utf-8")) + 4
            for name, value in step.headers.items()
        )
        if header_bytes > settings.max_header_bytes:
            raise PlanLimitError(f"step {step.step_order} headers exceed configured byte limit")
        payload_bytes = len(
            json.dumps(step.payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        )
        if payload_bytes > settings.max_payload_bytes:
            raise PlanLimitError(f"step {step.step_order} payload exceeds configured byte limit")
        if _nesting_depth(step.payload) > settings.max_payload_nesting:
            raise PlanLimitError(f"step {step.step_order} payload is nested too deeply")
