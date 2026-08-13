import json
import re
from collections.abc import Mapping
from datetime import date, datetime
from enum import Enum
from typing import Any, Protocol, TypeAlias
from uuid import UUID

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, SecretStr, TypeAdapter, ValidationError, model_validator

from app.core.config import Settings


class PlanningError(RuntimeError):
    """Raised when a prompt cannot be converted into a safe structured plan."""


class HTTPMethod(str, Enum):
    GET = "GET"
    HEAD = "HEAD"
    OPTIONS = "OPTIONS"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"


JsonScalar: TypeAlias = str | int | float | bool | None
INPUT_NAME_PATTERN = r"^[A-Za-z_][A-Za-z0-9_]*$"
INPUT_TOKEN_PATTERN = re.compile(r"\{\{\s*input\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
STEP_TOKEN_PATTERN = re.compile(r"\{\{\s*step_(\d+)\.output(?:\.[A-Za-z0-9_-]+)*\s*\}\}")
ASSERTION_PATH_PATTERN = re.compile(
    r"^(?:\$\.)?(?:[A-Za-z_][A-Za-z0-9_-]*|\d+)"
    r"(?:\.(?:[A-Za-z_][A-Za-z0-9_-]*|\d+))*$"
)
SECRET_INPUT_NAME_PATTERN = re.compile(
    r"(?:^|_)(?:api_?key|password|passwd|secret|credential|access_?token|auth_?token|"
    r"bearer_?token|private_?key)(?:$|_)",
    re.IGNORECASE,
)
SECRET_INPUT_TEXT_PATTERN = re.compile(
    r"\b(?:api[ -]?key|password|passwd|secret|credential|access[ -]?token|"
    r"auth(?:entication)?[ -]?token|bearer[ -]?token|private[ -]?key)\b",
    re.IGNORECASE,
)
_JSON_SCALAR_ADAPTER: TypeAdapter[JsonScalar] = TypeAdapter(JsonScalar)


class InputValidationError(ValueError):
    """Raised when run inputs do not satisfy a workflow plan's declarations."""


class AssertionOperator(str, Enum):
    EXISTS = "exists"
    EQUALS = "equals"
    NOT_EQUALS = "not_equals"
    CONTAINS = "contains"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"


class InputType(str, Enum):
    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"


class InputFormat(str, Enum):
    UUID = "uuid"
    EMAIL = "email"
    DATE = "date"
    DATETIME = "date-time"


class WorkflowInput(BaseModel):
    name: str = Field(pattern=INPUT_NAME_PATTERN)
    label: str = Field(min_length=1)
    description: str = ""
    type: InputType
    required: bool = True
    default: JsonScalar = None
    enum: list[JsonScalar] | None = None
    minimum: float | None = None
    maximum: float | None = None
    min_length: int | None = Field(default=None, ge=0, le=100_000)
    max_length: int | None = Field(default=None, ge=0, le=100_000)
    pattern: str | None = Field(default=None, max_length=500)
    format: InputFormat | None = None

    @model_validator(mode="after")
    def must_not_represent_a_secret(self) -> "WorkflowInput":
        if SECRET_INPUT_NAME_PATTERN.search(self.name) or SECRET_INPUT_TEXT_PATTERN.search(
            f"{self.label} {self.description}"
        ):
            raise ValueError(
                "runbook inputs cannot represent API keys, passwords, credentials, or secrets"
            )
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum cannot be greater than maximum")
        if (
            self.min_length is not None
            and self.max_length is not None
            and self.min_length > self.max_length
        ):
            raise ValueError("min_length cannot be greater than max_length")
        if self.type != InputType.STRING and any(
            value is not None
            for value in (self.min_length, self.max_length, self.pattern, self.format)
        ):
            raise ValueError("string constraints are only valid for string inputs")
        if self.type not in {InputType.INTEGER, InputType.NUMBER} and any(
            value is not None for value in (self.minimum, self.maximum)
        ):
            raise ValueError("minimum and maximum are only valid for numeric inputs")
        if self.pattern is not None:
            try:
                re.compile(self.pattern)
            except re.error as exc:
                raise ValueError("input pattern is not a valid regular expression") from exc
        if self.default is not None:
            self.validate_value(self.default)
        if self.enum is not None:
            if not self.enum:
                raise ValueError("enum must not be empty")
            for enum_value in self.enum:
                self.validate_value(enum_value, check_enum=False)
        return self

    def validate_value(self, value: JsonScalar, *, check_enum: bool = True) -> JsonScalar:
        if value is None:
            if self.required:
                raise InputValidationError(f"input {self.name} may not be null")
            return None
        valid_type = {
            InputType.STRING: isinstance(value, str),
            InputType.INTEGER: isinstance(value, int) and not isinstance(value, bool),
            InputType.NUMBER: isinstance(value, (int, float)) and not isinstance(value, bool),
            InputType.BOOLEAN: isinstance(value, bool),
        }[self.type]
        if not valid_type:
            raise InputValidationError(f"input {self.name} must be {self.type.value}")
        if (
            check_enum
            and self.enum is not None
            and not any(
                type(value) is type(candidate) and value == candidate for candidate in self.enum
            )
        ):
            raise InputValidationError(f"input {self.name} must be one of its declared enum values")
        if isinstance(value, str):
            if self.min_length is not None and len(value) < self.min_length:
                raise InputValidationError(f"input {self.name} is shorter than min_length")
            if self.max_length is not None and len(value) > self.max_length:
                raise InputValidationError(f"input {self.name} is longer than max_length")
            if self.pattern is not None and re.fullmatch(self.pattern, value) is None:
                raise InputValidationError(f"input {self.name} does not match its pattern")
            try:
                if self.format == InputFormat.UUID:
                    UUID(value)
                elif (
                    self.format == InputFormat.EMAIL
                    and re.fullmatch(
                        r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",
                        value,
                    )
                    is None
                ):
                    raise ValueError
                elif self.format == InputFormat.DATE:
                    date.fromisoformat(value)
                elif self.format == InputFormat.DATETIME:
                    datetime.fromisoformat(value.replace("Z", "+00:00"))
            except (ValueError, TypeError) as exc:
                raise InputValidationError(
                    f"input {self.name} must match format {self.format.value if self.format else ''}"
                ) from exc
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if self.minimum is not None and value < self.minimum:
                raise InputValidationError(f"input {self.name} is below minimum")
            if self.maximum is not None and value > self.maximum:
                raise InputValidationError(f"input {self.name} is above maximum")
        return value


class StepAssertion(BaseModel):
    path: str = Field(min_length=1)
    operator: AssertionOperator
    expected: JsonScalar = None
    description: str = ""

    @model_validator(mode="after")
    def has_a_safe_path_and_expected_value(self) -> "StepAssertion":
        if not ASSERTION_PATH_PATTERN.fullmatch(self.path):
            raise ValueError(
                "assertion path must use a safe dotted JSON path such as $.items.0.status"
            )
        if self.operator != AssertionOperator.EXISTS and "expected" not in self.model_fields_set:
            raise ValueError(f"assertion operator {self.operator.value} requires expected")
        return self


class PlannedStep(BaseModel):
    step_order: int = Field(ge=1)
    description: str = Field(min_length=1)
    method: HTTPMethod
    url: str = Field(min_length=1)
    headers: dict[str, str] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[int] = Field(default_factory=list)
    assertions: list[StepAssertion] = Field(default_factory=list)
    allow_mutation_retry: bool = False
    idempotent: bool = False

    @model_validator(mode="after")
    def dependencies_must_point_backwards(self) -> "PlannedStep":
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError("depends_on contains duplicate steps")
        if any(dependency < 1 or dependency >= self.step_order for dependency in self.depends_on):
            raise ValueError("dependencies must reference an earlier positive step")
        return self


class WorkflowPlan(BaseModel):
    inputs: list[WorkflowInput] = Field(default_factory=list)
    steps: list[PlannedStep] = Field(min_length=1)
    output_mapping: dict[str, Any] = Field(default_factory=dict)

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

        input_names = [input_definition.name for input_definition in self.inputs]
        if len(input_names) != len(set(input_names)):
            duplicates = sorted(name for name in set(input_names) if input_names.count(name) > 1)
            raise ValueError(f"input names must be unique: {', '.join(duplicates)}")

        serialized_plan = json.dumps(
            {
                "steps": [step.model_dump(mode="json") for step in self.steps],
                "output_mapping": self.output_mapping,
            },
            separators=(",", ":"),
        )
        referenced_inputs = {
            match.group(1) for match in INPUT_TOKEN_PATTERN.finditer(serialized_plan)
        }
        undeclared = sorted(referenced_inputs - set(input_names))
        if undeclared:
            raise ValueError(
                "input tokens must have matching input definitions: " + ", ".join(undeclared)
            )

        for step in self.steps:
            for authority_match in re.finditer(r"\{\{.*?\}\}", step.url):
                scheme_separator = step.url.find("://")
                authority_end = (
                    step.url.find("/", scheme_separator + 3) if scheme_separator >= 0 else -1
                )
                origin_end = len(step.url) if authority_end < 0 else authority_end
                if scheme_separator < 0 or authority_match.start() < origin_end:
                    raise ValueError("interpolation is not allowed in URL origins")

            serialized_step = json.dumps(step.model_dump(mode="json"), separators=(",", ":"))
            referenced_steps = {
                int(match.group(1)) for match in STEP_TOKEN_PATTERN.finditer(serialized_step)
            }
            invalid_references = sorted(
                reference for reference in referenced_steps if reference >= step.step_order
            )
            if invalid_references:
                raise ValueError(
                    f"step {step.step_order} interpolation must reference earlier steps: "
                    + ", ".join(str(reference) for reference in invalid_references)
                )
            reachable_dependencies: set[int] = set()
            pending_dependencies = list(step.depends_on)
            while pending_dependencies:
                dependency = pending_dependencies.pop()
                if dependency in reachable_dependencies:
                    continue
                reachable_dependencies.add(dependency)
                pending_dependencies.extend(self.steps[dependency - 1].depends_on)
            unreachable_references = sorted(referenced_steps - reachable_dependencies)
            if unreachable_references:
                raise ValueError(
                    f"step {step.step_order} interpolation must reference a declared "
                    "dependency or its dependency closure: "
                    + ", ".join(str(reference) for reference in unreachable_references)
                )
            if step.method in {
                HTTPMethod.POST,
                HTTPMethod.PUT,
                HTTPMethod.PATCH,
                HTTPMethod.DELETE,
            }:
                mutation_envelope = json.dumps(
                    {"url": step.url, "headers": step.headers, "payload": step.payload},
                    separators=(",", ":"),
                )
                if STEP_TOKEN_PATTERN.search(mutation_envelope):
                    raise ValueError(
                        "mutating steps may not depend on runtime step outputs because the exact "
                        "request must be reviewable before approval"
                    )

        mapping_steps = {
            int(match.group(1))
            for match in STEP_TOKEN_PATTERN.finditer(
                json.dumps(self.output_mapping, separators=(",", ":"))
            )
        }
        unknown_mapping_steps = sorted(mapping_steps - known)
        if unknown_mapping_steps:
            raise ValueError(
                "output_mapping references unknown steps: "
                + ", ".join(str(reference) for reference in unknown_mapping_steps)
            )
        return self

    def resolve_inputs(
        self,
        supplied: Mapping[str, JsonScalar] | None = None,
    ) -> dict[str, JsonScalar]:
        """Validate a run's inputs and apply declared defaults deterministically."""

        supplied_values = dict(supplied or {})
        definitions = {input_definition.name: input_definition for input_definition in self.inputs}
        unexpected = sorted(set(supplied_values) - set(definitions))
        if unexpected:
            raise InputValidationError("unexpected inputs: " + ", ".join(unexpected))

        normalized: dict[str, JsonScalar] = {}
        for name, value in supplied_values.items():
            try:
                scalar = _JSON_SCALAR_ADAPTER.validate_python(value, strict=True)
                normalized[name] = definitions[name].validate_value(scalar)
            except (ValidationError, InputValidationError) as exc:
                raise InputValidationError(str(exc)) from exc

        missing: list[str] = []
        for name, input_definition in definitions.items():
            if name in normalized:
                continue
            if input_definition.default is not None:
                normalized[name] = input_definition.default
            elif input_definition.required:
                missing.append(name)
            else:
                normalized[name] = None
        if missing:
            raise InputValidationError("missing required inputs: " + ", ".join(missing))
        return normalized

    def validate_inputs(
        self,
        supplied: Mapping[str, JsonScalar] | None = None,
    ) -> dict[str, JsonScalar]:
        """Backward-friendly alias for callers that use validation terminology."""

        return self.resolve_inputs(supplied)


class StructuredModel(Protocol):
    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Any: ...


PLANNER_SYSTEM_PROMPT = """You are APILoom's REST workflow planner.
Convert the user's request into a deterministic, sequentially ordered REST API DAG.
Return only fields defined by the supplied schema. Use absolute http:// or https:// URLs.
Declare identifiers and other values users are likely to change between runs in the inputs list.
Every input must declare one explicit type: string, integer, number, or boolean.
Reference those reusable values using exactly {{input.customer_id}} syntax. Every input token must
have a matching input definition with a useful label and description. Inputs are ordinary JSON
scalars only and must never be used for API keys, passwords, credentials, or other secrets.
When a later step needs an earlier response value, use exactly this interpolation syntax:
{{step_1.output.id}} or {{step_1.output.user_id}}. Tokens may appear in URLs, headers, or payloads.
Every dependency must point to an earlier step. Never invent or embed credentials. Do not turn
credentials from the prompt into inputs. Preserve non-secret endpoint details supplied by the user.
Never place an input token in a URL scheme, hostname, or port; origins must remain static and
reviewable. Add response assertions when the user explicitly states an expected behavior, and add
only conservative schema assertions when they are obvious. Do not invent brittle IDs, names,
counts, timestamps, or status-code assertions. Use safe dotted paths such as $.items.0.status.
When useful, provide a small output_mapping from meaningful step outputs so the workflow returns a
concise business-level JSON object. Never include credentials or request headers in output_mapping.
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
        if len(user_prompt) > self.settings.max_prompt_length:
            raise PlanningError(
                f"workflow prompt exceeds maximum length of {self.settings.max_prompt_length}"
            )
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
            plan = (
                result if isinstance(result, WorkflowPlan) else WorkflowPlan.model_validate(result)
            )
            from app.agent.validation import enforce_plan_limits

            enforce_plan_limits(plan, self.settings)
            return plan
        except PlanningError:
            raise
        except Exception as exc:
            raise PlanningError(f"planner returned an invalid workflow: {exc}") from exc
