from enum import Enum
from typing import Any, Protocol

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, SecretStr, model_validator

from app.core.config import Settings


class PlanningError(RuntimeError):
    """Raised when a prompt cannot be converted into a safe structured plan."""


class HTTPMethod(str, Enum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"


class PlannedStep(BaseModel):
    step_order: int = Field(ge=1)
    description: str = Field(min_length=1)
    method: HTTPMethod
    url: str = Field(min_length=1)
    headers: dict[str, str] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def dependencies_must_point_backwards(self) -> "PlannedStep":
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError("depends_on contains duplicate steps")
        if any(dependency < 1 or dependency >= self.step_order for dependency in self.depends_on):
            raise ValueError("dependencies must reference an earlier positive step")
        return self


class WorkflowPlan(BaseModel):
    steps: list[PlannedStep] = Field(min_length=1)

    @model_validator(mode="after")
    def steps_form_a_valid_dag(self) -> "WorkflowPlan":
        orders = [step.step_order for step in self.steps]
        expected = list(range(1, len(self.steps) + 1))
        if orders != expected:
            raise ValueError(f"step_order values must be sequential and ordered: {expected}")
        known = set(orders)
        for step in self.steps:
            if not set(step.depends_on).issubset(known):
                raise ValueError(f"step {step.step_order} references an unknown dependency")
        return self


class StructuredModel(Protocol):
    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Any: ...


PLANNER_SYSTEM_PROMPT = """You are APILoom's REST workflow planner.
Convert the user's request into a deterministic, sequentially ordered REST API DAG.
Return only fields defined by the supplied schema. Use absolute http:// or https:// URLs.
When a later step needs an earlier response value, use exactly this interpolation syntax:
{{step_1.output.id}} or {{step_1.output.user_id}}. Tokens may appear in URLs, headers, or payloads.
Every dependency must point to an earlier step. Never invent credentials. Preserve credentials or
endpoint details explicitly supplied by the user.
"""


class LLMPlanner:
    """Converts natural language to a validated REST DAG using structured output."""

    def __init__(self, settings: Settings, model: StructuredModel | None = None) -> None:
        self.settings = settings
        self._model = model

    def _get_model(self) -> StructuredModel:
        if self._model is not None:
            return self._model
        if self.settings.openai_api_key is None:
            raise PlanningError("OPENAI_API_KEY is required to plan a workflow")
        api_key: SecretStr = self.settings.openai_api_key
        self._model = ChatOpenAI(
            model=self.settings.openai_model,
            api_key=api_key,
            temperature=0,
        )
        return self._model

    async def plan(self, user_prompt: str) -> WorkflowPlan:
        if not user_prompt.strip():
            raise PlanningError("workflow prompt must not be empty")
        try:
            structured_model = self._get_model().with_structured_output(
                WorkflowPlan,
                # REST headers and payloads intentionally permit arbitrary keys,
                # which OpenAI's strict JSON Schema response format rejects.
                # Non-strict function calling still returns a Pydantic-validated
                # WorkflowPlan while retaining those dynamic request objects.
                method="function_calling",
                strict=False,
            )
            result = await structured_model.ainvoke(
                [
                    ("system", PLANNER_SYSTEM_PROMPT),
                    ("human", user_prompt),
                ]
            )
            return result if isinstance(result, WorkflowPlan) else WorkflowPlan.model_validate(result)
        except PlanningError:
            raise
        except Exception as exc:
            raise PlanningError(f"planner returned an invalid workflow: {exc}") from exc
