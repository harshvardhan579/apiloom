import gzip
import json

import httpx
import pytest
import respx
from sqlmodel import select

from app.agent.executor import (
    InterpolationError,
    RequestFailure,
    WorkflowExecutor,
    evaluate_assertion,
    interpolate,
    interpolate_url_inputs,
    interpolation_references,
    redact_secret_values,
    redact_headers,
    validate_request_url,
)
from app.agent.planner import InputValidationError, StepAssertion, WorkflowPlan
from app.db.models import (
    AssertionResult,
    AuditLevel,
    AuditLog,
    ExecutionStep,
    Workflow,
    WorkflowResult,
    WorkflowStatus,
)


async def _new_workflow(database, prompt: str = "run test") -> Workflow:
    async with database.session_factory() as session:
        workflow = Workflow(user_prompt=prompt)
        session.add(workflow)
        await session.commit()
        return workflow


def test_wire_url_input_encoding_matches_exact_preview_rules():
    rendered = interpolate_url_inputs(
        "https://api.example/items/{{input.id}}?next={{input.next}}",
        {"id": "../admin?role=root", "next": "/secrets&debug=1"},
    )
    assert rendered == (
        "https://api.example/items/..%2Fadmin%3Frole%3Droot?next=%2Fsecrets%26debug%3D1"
    )


def test_upstream_echoes_of_injected_secrets_are_redacted_recursively():
    secret = "intentional-credential-value"
    assert redact_secret_values(
        {"message": f"Authorization: Bearer {secret}", "nested": [secret, "ordinary"]},
        {secret},
    ) == {
        "message": "Authorization: Bearer [REDACTED]",
        "nested": ["[REDACTED]", "ordinary"],
    }


def _two_step_user_plan() -> WorkflowPlan:
    return WorkflowPlan.model_validate(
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
                    "description": "Fetch profile",
                    "method": "GET",
                    "url": "https://mock.api/users/{{step_1.output.user_id}}",
                    "depends_on": [1],
                },
            ]
        }
    )


def test_interpolate_preserves_full_token_types_and_embeds_strings():
    outputs = {1: {"id": 42, "profile": {"active": True}}}

    assert interpolate("{{step_1.output.id}}", outputs) == 42
    assert interpolate("/users/{{step_1.output.id}}", outputs) == "/users/42"
    assert interpolate({"active": "{{step_1.output.profile.active}}"}, outputs) == {"active": True}
    assert interpolation_references(
        {"url": "/{{step_1.output.id}}", "payload": {"id": "{{step_1.output.id}}"}}
    ) == ["{{step_1.output.id}}"]


def test_interpolate_recurses_through_input_tokens_and_preserves_scalar_types():
    values = {
        "url": "https://mock.api/posts/{{input.post_id}}",
        "headers": {"X-Enabled": "{{input.enabled}}"},
        "payload": {
            "post_id": "{{input.post_id}}",
            "ratio": "{{input.ratio}}",
            "nested": ["prefix-{{input.post_id}}", "{{input.optional}}"],
        },
    }

    assert interpolate(
        values,
        {},
        {"post_id": 42, "enabled": True, "ratio": 1.5, "optional": None},
    ) == {
        "url": "https://mock.api/posts/42",
        "headers": {"X-Enabled": True},
        "payload": {
            "post_id": 42,
            "ratio": 1.5,
            "nested": ["prefix-42", None],
        },
    }
    assert interpolation_references(values) == [
        "{{input.post_id}}",
        "{{input.enabled}}",
        "{{input.ratio}}",
        "{{input.optional}}",
    ]


def test_executor_rejects_non_http_request_urls():
    try:
        validate_request_url("file:///etc/passwd")
    except InterpolationError as exc:
        assert "HTTP or HTTPS" in str(exc)
    else:
        raise AssertionError("non-HTTP URL was accepted")


async def test_bounded_request_decodes_gzip_once_and_normalizes_headers(
    database,
    test_settings,
):
    expected = {"service": "ready", "items": [1, 2, 3]}
    decoded_body = json.dumps(expected).encode("utf-8")
    encoded_body = gzip.compress(decoded_body)

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "Content-Type": "application/json",
                "Content-Encoding": "gzip",
                "Content-Length": str(len(encoded_body)),
                "Transfer-Encoding": "chunked",
                "X-Upstream-Request-Id": "request-123",
            },
            content=encoded_body,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        executor = WorkflowExecutor(test_settings, database.session_factory, client)
        response = await executor._send_bounded_request(
            "GET", "https://mock.api/compressed", {}, {}
        )

    assert response.content == decoded_body
    assert response.json() == expected
    assert "content-encoding" not in response.headers
    assert "transfer-encoding" not in response.headers
    assert response.headers["content-type"] == "application/json"
    assert response.headers["x-upstream-request-id"] == "request-123"
    assert response.headers["content-length"] == str(len(decoded_body))


async def test_bounded_request_decodes_zstd_once_when_supported(
    database,
    test_settings,
):
    zstandard = pytest.importorskip("zstandard")
    expected = {"source": "zstd", "ok": True}
    decoded_body = json.dumps(expected).encode("utf-8")
    encoded_body = zstandard.ZstdCompressor().compress(decoded_body)

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "Content-Encoding": "zstd",
                "Content-Length": str(len(encoded_body)),
            },
            content=encoded_body,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        executor = WorkflowExecutor(test_settings, database.session_factory, client)
        response = await executor._send_bounded_request(
            "GET", "https://mock.api/zstd", {}, {}
        )

    assert response.content == decoded_body
    assert response.json() == expected
    assert "content-encoding" not in response.headers
    assert response.headers["content-length"] == str(len(decoded_body))


async def test_bounded_request_enforces_limit_on_decoded_compressed_body(
    database,
    test_settings,
):
    decoded_body = json.dumps({"data": "x" * 4096}).encode("utf-8")
    encoded_body = gzip.compress(decoded_body)
    decoded_limit = len(decoded_body) - 1
    assert len(encoded_body) < decoded_limit

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "application/json", "Content-Encoding": "gzip"},
            content=encoded_body,
        )

    limited_settings = test_settings.model_copy(
        update={"max_upstream_response_bytes": decoded_limit}
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        executor = WorkflowExecutor(limited_settings, database.session_factory, client)
        with pytest.raises(RequestFailure) as exc_info:
            await executor._send_bounded_request(
                "GET", "https://mock.api/compression-bomb", {}, {}
            )

    assert exc_info.value.response_status == 200
    assert exc_info.value.output_data == {
        "error": "upstream response too large",
        "limit_bytes": decoded_limit,
    }


async def test_bounded_request_preserves_normal_uncompressed_json(
    database,
    test_settings,
):
    expected = {"service": "ordinary", "ok": True}
    decoded_body = json.dumps(expected).encode("utf-8")

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "application/json", "X-Upstream": "preserved"},
            content=decoded_body,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        executor = WorkflowExecutor(test_settings, database.session_factory, client)
        response = await executor._send_bounded_request(
            "GET", "https://mock.api/uncompressed", {}, {}
        )

    assert response.content == decoded_body
    assert response.json() == expected
    assert "content-encoding" not in response.headers
    assert response.headers["x-upstream"] == "preserved"
    assert response.headers["content-length"] == str(len(decoded_body))


@respx.mock
async def test_executor_happy_path_runs_multistep_dag_with_interpolation(
    database,
    test_settings,
    external_client,
):
    create_route = respx.post("https://mock.api/users").mock(
        return_value=httpx.Response(201, json={"user_id": "usr_happy"})
    )
    fetch_route = respx.get("https://mock.api/users/usr_happy").mock(
        return_value=httpx.Response(200, json=[{"user_id": "usr_happy", "active": True}])
    )
    workflow = await _new_workflow(database, "happy path")
    executor = WorkflowExecutor(test_settings, database.session_factory, external_client)

    await executor.execute(workflow.id, _two_step_user_plan())

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        steps = list(
            (
                await session.execute(
                    select(ExecutionStep)
                    .where(ExecutionStep.workflow_id == workflow.id)
                    .order_by(ExecutionStep.step_order)
                )
            ).scalars()
        )
        warning_logs = list(
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.workflow_id == workflow.id,
                        AuditLog.level == AuditLevel.WARN,
                    )
                )
            ).scalars()
        )

    assert stored.status == WorkflowStatus.COMPLETED
    assert create_route.call_count == 1
    assert fetch_route.call_count == 1
    assert [step.response_status for step in steps] == [201, 200]
    assert steps[1].url == "https://mock.api/users/usr_happy"
    assert steps[1].output_data == {
        "items": [{"user_id": "usr_happy", "active": True}],
        "count": 1,
    }
    assert warning_logs == []


@respx.mock
async def test_executor_interpolates_and_recovers_from_503_and_500(
    database,
    test_settings,
    external_client,
):
    create_route = respx.post("https://mock.api/users").mock(
        side_effect=[
            httpx.Response(503, json={"error": "warming up"}),
            httpx.Response(500, json={"error": "one more transient failure"}),
            httpx.Response(201, json={"user_id": "usr_123"}),
        ]
    )
    fetch_route = respx.get("https://mock.api/users/usr_123").mock(
        return_value=httpx.Response(200, json={"user_id": "usr_123", "name": "Ada"})
    )
    workflow = await _new_workflow(database)
    executor = WorkflowExecutor(test_settings, database.session_factory, external_client)

    plan_data = _two_step_user_plan().model_dump(mode="json")
    plan_data["steps"][0].update({"allow_mutation_retry": True, "idempotent": True})
    await executor.execute(workflow.id, WorkflowPlan.model_validate(plan_data))

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        steps = list(
            (
                await session.execute(
                    select(ExecutionStep)
                    .where(ExecutionStep.workflow_id == workflow.id)
                    .order_by(ExecutionStep.step_order)
                )
            ).scalars()
        )
        logs = list(
            (
                await session.execute(
                    select(AuditLog)
                    .where(AuditLog.workflow_id == workflow.id)
                    .order_by(AuditLog.timestamp)
                )
            ).scalars()
        )

    assert stored.status == WorkflowStatus.COMPLETED
    assert create_route.call_count == 3
    assert fetch_route.called
    assert steps[1].url == "https://mock.api/users/usr_123"
    assert steps[1].output_data["name"] == "Ada"
    assert any(log.level == AuditLevel.WARN and "retry" in log.message for log in logs)


@respx.mock
async def test_executor_retries_503_429_and_timeout_with_exponential_backoff(
    database,
    test_settings,
    external_client,
):
    url = "https://mock.api/resilient"
    timeout = httpx.ReadTimeout("upstream timed out", request=httpx.Request("GET", url))
    route = respx.get(url).mock(
        side_effect=[
            httpx.Response(503, json={"error": "unavailable"}),
            httpx.Response(429, json={"error": "rate limited"}),
            timeout,
            httpx.Response(200, json={"recovered": True}),
        ]
    )
    retry_settings = test_settings.model_copy(
        update={
            "max_retry_attempts": 4,
            "retry_min_wait_seconds": 0.001,
            "retry_max_wait_seconds": 0.01,
        }
    )
    plan = WorkflowPlan.model_validate(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "Exercise all retryable failures",
                    "method": "GET",
                    "url": url,
                }
            ]
        }
    )
    workflow = await _new_workflow(database, "retry every transient failure")
    executor = WorkflowExecutor(retry_settings, database.session_factory, external_client)

    await executor.execute(workflow.id, plan)

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
        warnings = list(
            (
                await session.execute(
                    select(AuditLog)
                    .where(
                        AuditLog.workflow_id == workflow.id,
                        AuditLog.level == AuditLevel.WARN,
                    )
                    .order_by(AuditLog.timestamp)
                )
            ).scalars()
        )

    assert stored.status == WorkflowStatus.COMPLETED
    assert step.output_data == {"recovered": True}
    assert route.call_count == 4
    assert len(warnings) == 3
    assert "HTTP status 503" in warnings[0].message
    assert "waiting 0.001s" in warnings[0].message
    assert "HTTP status 429" in warnings[1].message
    assert "waiting 0.002s" in warnings[1].message
    assert "ReadTimeout" in warnings[2].message
    assert "waiting 0.004s" in warnings[2].message


@respx.mock
async def test_executor_fails_gracefully_on_malformed_json(
    database,
    test_settings,
    external_client,
):
    respx.get("https://mock.api/broken").mock(
        return_value=httpx.Response(200, text="this is not JSON")
    )
    plan = WorkflowPlan.model_validate(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "Read malformed response",
                    "method": "GET",
                    "url": "https://mock.api/broken",
                }
            ]
        }
    )
    workflow = await _new_workflow(database)
    executor = WorkflowExecutor(test_settings, database.session_factory, external_client)

    await executor.execute(workflow.id, plan)

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
        error_log = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.workflow_id == workflow.id,
                    AuditLog.level == AuditLevel.ERROR,
                )
            )
        ).scalar_one()

    assert stored.status == WorkflowStatus.FAILED
    assert step.response_status == 200
    assert step.output_data["error"] == "malformed JSON"
    assert "malformed JSON" in error_log.message


def _reusable_post_plan(default: int | None = None) -> WorkflowPlan:
    input_definition = {
        "name": "post_id",
        "label": "Post ID",
        "description": "The numeric post identifier",
        "type": "integer",
    }
    if default is not None:
        input_definition["default"] = default
    return WorkflowPlan.model_validate(
        {
            "inputs": [input_definition],
            "steps": [
                {
                    "step_order": 1,
                    "description": "Fetch a post",
                    "method": "GET",
                    "url": "https://mock.api/posts/{{input.post_id}}",
                    "headers": {"X-Post": "post-{{input.post_id}}"},
                    "payload": {"requested_id": "{{input.post_id}}"},
                }
            ],
        }
    )


@respx.mock
async def test_executor_validates_inputs_before_any_outbound_request(
    database,
    test_settings,
    external_client,
):
    route = respx.get("https://mock.api/posts/1").mock(
        return_value=httpx.Response(200, json={"id": 1})
    )
    workflow = await _new_workflow(database, "missing input")
    executor = WorkflowExecutor(test_settings, database.session_factory, external_client)

    with pytest.raises(InputValidationError, match="missing required inputs: post_id"):
        await executor.execute(workflow.id, _reusable_post_plan())

    assert route.call_count == 0
    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        steps = list(
            (
                await session.execute(
                    select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
                )
            ).scalars()
        )
    assert stored.status == WorkflowStatus.PENDING
    assert steps == []


@respx.mock
async def test_executor_reuses_plan_with_different_inputs_and_persists_resolved_requests(
    database,
    test_settings,
    external_client,
):
    first_route = respx.get("https://mock.api/posts/1").mock(
        return_value=httpx.Response(200, json={"id": 1})
    )
    second_route = respx.get("https://mock.api/posts/2").mock(
        return_value=httpx.Response(200, json={"id": 2})
    )
    first_workflow = await _new_workflow(database, "first run")
    second_workflow = await _new_workflow(database, "second run")
    plan = _reusable_post_plan()
    executor = WorkflowExecutor(test_settings, database.session_factory, external_client)

    await executor.execute(first_workflow.id, plan, {"post_id": 1})
    await executor.execute(second_workflow.id, plan, {"post_id": 2})

    async with database.session_factory() as session:
        steps = list(
            (await session.execute(select(ExecutionStep).order_by(ExecutionStep.url))).scalars()
        )

    assert first_route.call_count == 1
    assert second_route.call_count == 1
    assert [step.url for step in steps] == [
        "https://mock.api/posts/1",
        "https://mock.api/posts/2",
    ]
    assert [step.payload for step in steps] == [{"requested_id": 1}, {"requested_id": 2}]
    assert [step.headers for step in steps] == [{"X-Post": "post-1"}, {"X-Post": "post-2"}]


@respx.mock
async def test_executor_applies_default_input_values(
    database,
    test_settings,
    external_client,
):
    route = respx.get("https://mock.api/posts/9").mock(
        return_value=httpx.Response(200, json={"id": 9})
    )
    workflow = await _new_workflow(database, "default input")
    executor = WorkflowExecutor(test_settings, database.session_factory, external_client)

    await executor.execute(workflow.id, _reusable_post_plan(default=9))

    assert route.call_count == 1
    async with database.session_factory() as session:
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
    assert step.url == "https://mock.api/posts/9"
    assert step.payload == {"requested_id": 9}


def test_assertions_support_nested_arrays_null_exists_equals_and_comparisons():
    data = {
        "nullable": None,
        "user": {"id": 42},
        "items": [{"status": "active", "score": 9}],
    }

    present_null = evaluate_assertion(StepAssertion(path="nullable", operator="exists"), data, {})
    missing = evaluate_assertion(StepAssertion(path="missing", operator="exists"), data, {})
    nested = evaluate_assertion(
        StepAssertion(path="$.items.0.status", operator="equals", expected="active"),
        data,
        {},
    )
    numeric = evaluate_assertion(
        StepAssertion(path="items.0.score", operator="gte", expected=9), data, {}
    )

    assert present_null.passed is True
    assert present_null.actual is None
    assert missing.passed is False
    assert missing.actual == {"missing": True}
    assert nested.passed is True
    assert numeric.passed is True


def test_assertion_expected_values_interpolate_inputs_with_scalar_types():
    evaluation = evaluate_assertion(
        StepAssertion(path="id", operator="equals", expected="{{input.post_id}}"),
        {"id": 7},
        {},
        {"post_id": 7},
    )

    assert evaluation.expected == 7
    assert evaluation.passed is True


def test_sensitive_header_redaction_is_case_insensitive_and_extensible():
    assert redact_headers(
        {
            "Authorization": "Bearer visible-only-outbound",
            "x-API-KEY": "visible-only-outbound",
            "Cookie": "visible-only-outbound",
            "X-Custom-Credential": "visible-only-outbound",
            "X-Connection": "visible-only-outbound",
            "Accept": "application/json",
        },
        additional_sensitive_names={"X-Connection"},
    ) == {
        "Authorization": "[REDACTED]",
        "x-API-KEY": "[REDACTED]",
        "Cookie": "[REDACTED]",
        "X-Custom-Credential": "[REDACTED]",
        "X-Connection": "[REDACTED]",
        "Accept": "application/json",
    }


@respx.mock
async def test_credentials_are_exact_origin_bound_and_never_persisted(
    database,
    test_settings,
    external_client,
):
    matching = respx.get("https://mock.api/private").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    other = respx.get("https://other.mock.api/public").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    plan = WorkflowPlan.model_validate(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "Authenticated fetch",
                    "method": "GET",
                    "url": "https://mock.api/private",
                    "headers": {"Authorization": "manually-planned-value"},
                },
                {
                    "step_order": 2,
                    "description": "Public fetch",
                    "method": "GET",
                    "url": "https://other.mock.api/public",
                    "depends_on": [1],
                },
            ]
        }
    )
    workflow = await _new_workflow(database, "origin-bound")
    executor = WorkflowExecutor(test_settings, database.session_factory, external_client)

    await executor.execute(
        workflow.id,
        plan,
        origin_headers={
            "https://mock.api": {
                "Authorization": "Bearer ephemeral-secret",
                "X-APILoom-Test": "ephemeral-api-key",
            }
        },
    )

    assert matching.calls[0].request.headers["Authorization"] == "Bearer ephemeral-secret"
    assert matching.calls[0].request.headers["X-APILoom-Test"] == "ephemeral-api-key"
    assert "Authorization" not in other.calls[0].request.headers
    assert "X-APILoom-Test" not in other.calls[0].request.headers
    async with database.session_factory() as session:
        steps = list(
            (
                await session.execute(
                    select(ExecutionStep)
                    .where(ExecutionStep.workflow_id == workflow.id)
                    .order_by(ExecutionStep.step_order)
                )
            ).scalars()
        )
        logs = list(
            (
                await session.execute(select(AuditLog).where(AuditLog.workflow_id == workflow.id))
            ).scalars()
        )
    assert steps[0].headers == {
        "Authorization": "[REDACTED]",
        "X-APILoom-Test": "[REDACTED]",
    }
    assert steps[1].headers == {}
    persisted = repr([step.headers for step in steps]) + repr([log.message for log in logs])
    assert "ephemeral-secret" not in persisted
    assert "ephemeral-api-key" not in persisted
    assert "manually-planned-value" not in persisted


@respx.mock
async def test_successful_assertions_and_output_mapping_are_persisted(
    database,
    test_settings,
    external_client,
):
    route = respx.get("https://mock.api/posts/7").mock(
        return_value=httpx.Response(200, json={"id": 7, "title": "Trusted"})
    )
    plan = WorkflowPlan.model_validate(
        {
            "inputs": [{"name": "post_id", "label": "Post ID", "type": "integer"}],
            "steps": [
                {
                    "step_order": 1,
                    "description": "Fetch a post",
                    "method": "GET",
                    "url": "https://mock.api/posts/{{input.post_id}}",
                    "assertions": [
                        {
                            "path": "$.id",
                            "operator": "equals",
                            "expected": "{{input.post_id}}",
                        },
                        {"path": "$.title", "operator": "exists"},
                    ],
                }
            ],
            "output_mapping": {
                "post_id": "{{step_1.output.id}}",
                "title": "{{step_1.output.title}}",
            },
        }
    )
    workflow = await _new_workflow(database, "assertions pass")
    executor = WorkflowExecutor(test_settings, database.session_factory, external_client)

    await executor.execute(workflow.id, plan, {"post_id": 7})

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        results = list(
            (
                await session.execute(
                    select(AssertionResult)
                    .where(AssertionResult.workflow_id == workflow.id)
                    .order_by(AssertionResult.assertion_order)
                )
            ).scalars()
        )
        outcome = await session.get(WorkflowResult, workflow.id)
    assert route.call_count == 1
    assert stored.status == WorkflowStatus.COMPLETED
    assert [result.passed for result in results] == [True, True]
    assert results[0].expected == 7
    assert outcome.output_data == {"post_id": 7, "title": "Trusted"}


@respx.mock
async def test_failed_assertion_preserves_response_and_persists_concise_failure_without_retry(
    database,
    test_settings,
    external_client,
):
    route = respx.get("https://mock.api/posts/8").mock(
        return_value=httpx.Response(200, json={"id": 8, "title": "Inspectable"})
    )
    plan = WorkflowPlan.model_validate(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "Fetch and verify",
                    "method": "GET",
                    "url": "https://mock.api/posts/8",
                    "assertions": [{"path": "$.id", "operator": "equals", "expected": 9}],
                }
            ]
        }
    )
    workflow = await _new_workflow(database, "assertion fails")
    executor = WorkflowExecutor(test_settings, database.session_factory, external_client)

    await executor.execute(workflow.id, plan)

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
        assertion = (
            await session.execute(
                select(AssertionResult).where(AssertionResult.workflow_id == workflow.id)
            )
        ).scalar_one()
        outcome = await session.get(WorkflowResult, workflow.id)
    assert route.call_count == 1
    assert stored.status == WorkflowStatus.FAILED
    assert step.response_status == 200
    assert step.output_data == {"id": 8, "title": "Inspectable"}
    assert assertion.passed is False
    assert outcome.output_data["error"] == "assertion_failed"
    assert outcome.output_data["failed_step"] == 1
    assert "Expected $.id to equal 9" in outcome.output_data["message"]
    assert "Inspectable" not in outcome.output_data["message"]


@respx.mock
async def test_empty_output_mapping_uses_final_normalized_step_output(
    database,
    test_settings,
    external_client,
):
    respx.get("https://mock.api/items").mock(
        return_value=httpx.Response(200, json=[{"id": 1}, {"id": 2}])
    )
    plan = WorkflowPlan.model_validate(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "Fetch items",
                    "method": "GET",
                    "url": "https://mock.api/items",
                }
            ]
        }
    )
    workflow = await _new_workflow(database, "fallback output")
    executor = WorkflowExecutor(test_settings, database.session_factory, external_client)

    await executor.execute(workflow.id, plan)

    async with database.session_factory() as session:
        outcome = await session.get(WorkflowResult, workflow.id)
    assert outcome.output_data == {"items": [{"id": 1}, {"id": 2}], "count": 2}
