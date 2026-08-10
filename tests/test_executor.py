import httpx
import respx
from sqlmodel import select

from app.agent.executor import InterpolationError, WorkflowExecutor, interpolate, validate_request_url
from app.agent.planner import WorkflowPlan
from app.db.models import AuditLevel, AuditLog, ExecutionStep, Workflow, WorkflowStatus


async def _new_workflow(database, prompt: str = "run test") -> Workflow:
    async with database.session_factory() as session:
        workflow = Workflow(user_prompt=prompt)
        session.add(workflow)
        await session.commit()
        return workflow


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


def test_executor_rejects_non_http_request_urls():
    try:
        validate_request_url("file:///etc/passwd")
    except InterpolationError as exc:
        assert "HTTP or HTTPS" in str(exc)
    else:
        raise AssertionError("non-HTTP URL was accepted")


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
        return_value=httpx.Response(200, json={"user_id": "usr_happy", "active": True})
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
    assert steps[1].output_data == {"user_id": "usr_happy", "active": True}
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
    assert "upstream timed out" in warnings[2].message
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
