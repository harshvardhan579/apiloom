import pytest

from app.agent.planner import WorkflowPlan
from app.agent.validation import PlanLimitError, enforce_plan_limits
from app.core.config import Settings


def _plan(*, inputs=None, steps=None) -> WorkflowPlan:
    return WorkflowPlan.model_validate(
        {
            "inputs": inputs or [],
            "steps": steps
            or [
                {
                    "step_order": 1,
                    "description": "bounded",
                    "method": "GET",
                    "url": "https://api.example.test/resource",
                }
            ],
        }
    )


@pytest.mark.parametrize(
    ("plan", "setting", "message"),
    [
        (
            _plan(inputs=[{"name": "item", "label": "Item", "type": "string"}]),
            {"max_workflow_inputs": 0},
            "inputs",
        ),
        (
            _plan(
                steps=[
                    {"step_order": 1, "description": "one", "method": "GET", "url": "https://api.example.test/1"},
                    {"step_order": 2, "description": "two", "method": "GET", "url": "https://api.example.test/2"},
                ]
            ),
            {"max_workflow_steps": 1},
            "steps",
        ),
        (
            _plan(
                steps=[
                    {"step_order": 1, "description": "one", "method": "GET", "url": "https://api.example.test/1"},
                    {"step_order": 2, "description": "two", "method": "GET", "url": "https://api.example.test/2", "depends_on": [1]},
                ]
            ),
            {"max_dependency_count": 0},
            "dependency",
        ),
        (
            _plan(steps=[{"step_order": 1, "description": "URL", "method": "GET", "url": "https://api.example.test/" + "x" * 200}]),
            {"max_url_length": 128},
            "URL",
        ),
        (
            _plan(steps=[{"step_order": 1, "description": "headers", "method": "GET", "url": "https://api.example.test", "headers": {"X-One": "1", "X-Two": "2"}}]),
            {"max_header_count": 1},
            "too many headers",
        ),
        (
            _plan(steps=[{"step_order": 1, "description": "payload", "method": "POST", "url": "https://api.example.test", "payload": {"value": "x" * 1100}}]),
            {"max_payload_bytes": 1024},
            "payload exceeds",
        ),
        (
            _plan(steps=[{"step_order": 1, "description": "depth", "method": "POST", "url": "https://api.example.test", "payload": {"a": {"b": {"c": 1}}}}]),
            {"max_payload_nesting": 2},
            "nested too deeply",
        ),
    ],
)
def test_plan_limits_reject_each_structural_boundary(plan, setting, message):
    settings = Settings().model_copy(update=setting)
    with pytest.raises(PlanLimitError, match=message):
        enforce_plan_limits(plan, settings)


def test_plan_limits_accept_values_at_the_boundary():
    plan = _plan(inputs=[{"name": "item", "label": "Item", "type": "string"}])
    settings = Settings().model_copy(update={"max_workflow_inputs": 1, "max_workflow_steps": 1})
    enforce_plan_limits(plan, settings)
