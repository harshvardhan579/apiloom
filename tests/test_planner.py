import pytest
from pydantic import ValidationError

from app.agent.planner import (
    InputValidationError,
    LLMPlanner,
    PLANNER_SYSTEM_PROMPT,
    PlanningError,
    WorkflowPlan,
)
from app.core.config import Settings


class FakeStructuredModel:
    def __init__(self, result):
        self.result = result
        self.schema = None
        self.method = None
        self.strict = None
        self.messages = None

    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        self.method = kwargs.get("method")
        self.strict = kwargs.get("strict")
        return self

    async def ainvoke(self, messages):
        self.messages = messages
        return self.result


async def test_planner_uses_openai_structured_output_contract():
    model = FakeStructuredModel(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "Create user",
                    "method": "POST",
                    "url": "https://mock.api/users",
                    "payload": {"name": "Ada"},
                },
                {
                    "step_order": 2,
                    "description": "Fetch user",
                    "method": "GET",
                    "url": "https://mock.api/users/{{step_1.output.user_id}}",
                    "depends_on": [1],
                },
            ]
        }
    )
    planner = LLMPlanner(Settings(), model=model)

    plan = await planner.plan("Create a user, then fetch that user")

    assert isinstance(plan, WorkflowPlan)
    assert plan.steps[1].depends_on == [1]
    assert model.schema is WorkflowPlan
    assert model.method == "function_calling"
    assert model.strict is False
    assert model.messages[1][1] == "Create a user, then fetch that user"


async def test_planner_rejects_invalid_schema_as_controlled_error():
    model = FakeStructuredModel(
        {
            "steps": [
                {
                    "step_order": 2,
                    "description": "Out of order",
                    "method": "GET",
                    "url": "https://mock.api/users",
                }
            ]
        }
    )
    planner = LLMPlanner(Settings(), model=model)

    with pytest.raises(PlanningError, match="invalid workflow"):
        await planner.plan("bad plan")


async def test_planner_requires_api_key_when_no_model_is_injected():
    planner = LLMPlanner(Settings(openai_api_key=None))

    with pytest.raises(PlanningError, match="OPENAI_API_KEY"):
        await planner.plan("Create something")


def _input_plan(**input_overrides) -> WorkflowPlan:
    input_definition = {
        "name": "post_id",
        "label": "Post ID",
        "description": "The post to fetch",
        "type": "integer",
        **input_overrides,
    }
    return WorkflowPlan.model_validate(
        {
            "inputs": [input_definition],
            "steps": [
                {
                    "step_order": 1,
                    "description": "Fetch the post",
                    "method": "GET",
                    "url": "https://mock.api/posts/{{input.post_id}}",
                }
            ],
        }
    )


def test_workflow_inputs_require_valid_unique_names():
    with pytest.raises(ValidationError, match="string_pattern_mismatch"):
        _input_plan(name="post-id")

    with pytest.raises(ValidationError, match="input names must be unique"):
        WorkflowPlan.model_validate(
            {
                "inputs": [
                    {"name": "post_id", "label": "First post ID", "type": "integer"},
                    {"name": "post_id", "label": "Second post ID", "type": "integer"},
                ],
                "steps": [
                    {
                        "step_order": 1,
                        "description": "Fetch a post",
                        "method": "GET",
                        "url": "https://mock.api/posts/{{input.post_id}}",
                    }
                ],
            }
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "api_key"),
        ("name", "access_token"),
        ("name", "database_password"),
        ("label", "Bearer token"),
        ("description", "Enter an API key used to authorize the request"),
    ],
)
def test_workflow_inputs_reject_secret_like_definitions(field, value):
    with pytest.raises(ValidationError, match="cannot represent API keys"):
        _input_plan(**{field: value})


def test_workflow_plan_rejects_undeclared_input_tokens():
    with pytest.raises(ValidationError, match="matching input definitions: post_id"):
        WorkflowPlan.model_validate(
            {
                "steps": [
                    {
                        "step_order": 1,
                        "description": "Fetch a post",
                        "method": "GET",
                        "url": "https://mock.api/posts/{{input.post_id}}",
                    }
                ]
            }
        )


def test_workflow_plan_resolves_required_default_optional_and_extra_inputs():
    required_plan = _input_plan()
    with pytest.raises(InputValidationError, match="missing required inputs: post_id"):
        required_plan.resolve_inputs()
    with pytest.raises(InputValidationError, match="unexpected inputs: extra"):
        required_plan.resolve_inputs({"post_id": 1, "extra": True})
    with pytest.raises(InputValidationError, match="valid string|must be integer"):
        required_plan.resolve_inputs({"post_id": {"nested": "invalid"}})  # type: ignore[dict-item]

    assert _input_plan(default=7).resolve_inputs() == {"post_id": 7}
    assert _input_plan(required=False).resolve_inputs() == {"post_id": None}
    with pytest.raises(InputValidationError, match="must be integer"):
        required_plan.validate_inputs({"post_id": False})


def test_planner_prompt_declares_reusable_input_and_secret_rules():
    assert "{{input.customer_id}}" in PLANNER_SYSTEM_PROMPT
    assert "must never be used for API keys" in PLANNER_SYSTEM_PROMPT
    assert "{{step_1.output.id}}" in PLANNER_SYSTEM_PROMPT


def test_workflow_plan_defaults_keep_day_one_documents_compatible():
    plan = WorkflowPlan.model_validate(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "Fetch a post",
                    "method": "GET",
                    "url": "https://mock.api/posts/1",
                }
            ]
        }
    )

    assert plan.steps[0].assertions == []
    assert plan.output_mapping == {}


def test_assertion_paths_and_expected_values_are_validated():
    plan = WorkflowPlan.model_validate(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "Fetch a post",
                    "method": "GET",
                    "url": "https://mock.api/posts/1",
                    "assertions": [
                        {"path": "$.items.0.id", "operator": "exists"},
                        {"path": "items.0.status", "operator": "equals", "expected": None},
                    ],
                }
            ]
        }
    )
    assert len(plan.steps[0].assertions) == 2

    with pytest.raises(ValidationError, match="requires expected"):
        WorkflowPlan.model_validate(
            {
                "steps": [
                    {
                        "step_order": 1,
                        "description": "Fetch",
                        "method": "GET",
                        "url": "https://mock.api/posts/1",
                        "assertions": [{"path": "id", "operator": "equals"}],
                    }
                ]
            }
        )
    with pytest.raises(ValidationError, match="safe dotted JSON path"):
        WorkflowPlan.model_validate(
            {
                "steps": [
                    {
                        "step_order": 1,
                        "description": "Fetch",
                        "method": "GET",
                        "url": "https://mock.api/posts/1",
                        "assertions": [{"path": "items[0].id", "operator": "exists"}],
                    }
                ]
            }
        )


@pytest.mark.parametrize(
    "url",
    [
        "https://{{input.host}}/posts/1",
        "{{input.scheme}}://api.example.com/posts/1",
        "https://api.example.com:{{input.port}}/posts/1",
    ],
)
def test_workflow_plan_prohibits_input_interpolation_in_url_origins(url):
    with pytest.raises(ValidationError, match="not allowed in URL origins"):
        WorkflowPlan.model_validate(
            {
                "inputs": [
                    {"name": "host", "label": "Host", "type": "string"},
                    {"name": "scheme", "label": "Scheme", "type": "string"},
                    {"name": "port", "label": "Port", "type": "integer"},
                ],
                "steps": [
                    {
                        "step_order": 1,
                        "description": "Fetch",
                        "method": "GET",
                        "url": url,
                    }
                ],
            }
        )


def test_workflow_plan_validates_output_mapping_references():
    plan = WorkflowPlan.model_validate(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "Fetch",
                    "method": "GET",
                    "url": "https://mock.api/posts/1",
                }
            ],
            "output_mapping": {"id": "{{step_1.output.id}}"},
        }
    )
    assert plan.output_mapping == {"id": "{{step_1.output.id}}"}

    with pytest.raises(ValidationError, match="unknown steps: 2"):
        WorkflowPlan.model_validate(
            {
                "steps": [
                    {
                        "step_order": 1,
                        "description": "Fetch",
                        "method": "GET",
                        "url": "https://mock.api/posts/1",
                    }
                ],
                "output_mapping": {"id": "{{step_2.output.id}}"},
            }
        )


def test_step_output_interpolation_requires_dependency_reachability():
    with pytest.raises(ValidationError, match="dependency or its dependency closure"):
        WorkflowPlan.model_validate(
            {
                "steps": [
                    {
                        "step_order": 1,
                        "description": "Source",
                        "method": "GET",
                        "url": "https://source.example/data",
                    },
                    {
                        "step_order": 2,
                        "description": "Unreachable reference",
                        "method": "GET",
                        "url": "https://sink.example/{{step_1.output.id}}",
                        "depends_on": [],
                    },
                ]
            }
        )
