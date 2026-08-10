import pytest

from app.agent.planner import LLMPlanner, PlanningError, WorkflowPlan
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
