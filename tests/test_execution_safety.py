import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx
from sqlmodel import select

from app.agent.executor import WorkflowExecutor, reconcile_stale_workflows
from app.agent.planner import WorkflowPlan
from app.agent.retry import build_retry_policy, parse_retry_after
from app.db.models import AuditLog, ExecutionStep, Workflow, WorkflowResult, WorkflowStatus, utc_now


async def _workflow(database, *, status: WorkflowStatus = WorkflowStatus.PENDING) -> Workflow:
    async with database.session_factory() as session:
        workflow = Workflow(user_prompt="execution safety", status=status)
        session.add(workflow)
        await session.commit()
        return workflow


def _plan(method: str, *, headers=None, payload=None, **retry_fields) -> WorkflowPlan:
    return WorkflowPlan.model_validate(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "bounded request",
                    "method": method,
                    "url": "https://mock.api/resource",
                    "headers": headers or {},
                    "payload": payload or {},
                    **retry_fields,
                }
            ]
        }
    )


async def _require_transport_entry(
    request_started: asyncio.Event,
    execution_task: asyncio.Task[None],
    *,
    diagnostic: str,
) -> None:
    """Prove transport entry without relying on a scheduling-duration guess."""

    entry_task = asyncio.create_task(request_started.wait())
    done, _ = await asyncio.wait(
        {entry_task, execution_task},
        timeout=2.0,
        return_when=asyncio.FIRST_COMPLETED,
    )
    if entry_task in done:
        return

    entry_task.cancel()
    await asyncio.gather(entry_task, return_exceptions=True)
    if execution_task in done:
        pytest.fail(f"{diagnostic}: workflow completed before transport entry")
    pytest.fail(f"{diagnostic}: transport was not entered within the 2s guard")


def test_retry_policy_requires_explicit_mutation_opt_in_and_idempotency():
    default_post = build_retry_policy(method="POST", headers={}, max_attempts=4)
    opt_in_only = build_retry_policy(
        method="PATCH", headers={}, max_attempts=4, allow_mutation_retry=True
    )
    protected = build_retry_policy(
        method="DELETE",
        headers={"iDeMpOtEnCy-KeY": "operation-123"},
        max_attempts=4,
        allow_mutation_retry=True,
    )
    declared = build_retry_policy(
        method="PUT",
        headers={},
        max_attempts=4,
        allow_mutation_retry=True,
        idempotent=True,
    )

    assert default_post.max_attempts == 1
    assert opt_in_only.max_attempts == 1
    assert protected.max_attempts == 4
    assert protected.idempotency_protected is True
    assert declared.max_attempts == 4

    for safe_method in ("GET", "HEAD", "OPTIONS"):
        safe = build_retry_policy(
            method=safe_method, headers={}, max_attempts=4
        )
        assert safe.retry_enabled is True
        assert safe.max_attempts == 4


def test_retry_after_supports_seconds_dates_invalid_values_and_maximum_cap():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    assert parse_retry_after("3", now=now, max_delay_seconds=8) == 3
    assert parse_retry_after("300", now=now, max_delay_seconds=8) == 8
    assert parse_retry_after(
        "Thu, 01 Jan 2026 00:00:05 GMT", now=now, max_delay_seconds=8
    ) == 5
    assert parse_retry_after("not-a-delay", now=now, max_delay_seconds=8) is None


@respx.mock
async def test_post_503_is_not_retried_by_default(database, test_settings, external_client):
    route = respx.post("https://mock.api/resource").mock(
        side_effect=[
            httpx.Response(503, json={"error": "unavailable"}),
            httpx.Response(200, json={"should_not": "happen"}),
        ]
    )
    workflow = await _workflow(database)

    await WorkflowExecutor(test_settings, database.session_factory, external_client).execute(
        workflow.id, _plan("POST")
    )

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
    assert route.call_count == 1
    assert stored.status == WorkflowStatus.FAILED
    assert step.attempt_count == 1
    assert step.retry_policy["retry_enabled"] is False


@respx.mock
async def test_post_read_timeout_records_unknown_outcome(database, test_settings, external_client):
    timeout = httpx.ReadTimeout(
        "socket closed", request=httpx.Request("POST", "https://mock.api/resource")
    )
    route = respx.post("https://mock.api/resource").mock(side_effect=timeout)
    workflow = await _workflow(database)

    await WorkflowExecutor(test_settings, database.session_factory, external_client).execute(
        workflow.id, _plan("POST")
    )

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
        result = await session.get(WorkflowResult, workflow.id)
    assert route.call_count == 1
    assert stored.status == WorkflowStatus.UNKNOWN_OUTCOME
    assert step.outcome == "UNKNOWN_OUTCOME"
    assert result.output_data["error"] == "unknown_outcome"


@respx.mock
async def test_redirect_is_not_followed_or_treated_as_success(
    database, test_settings, external_client
):
    redirect = respx.get("https://mock.api/resource").mock(
        return_value=httpx.Response(
            302,
            headers={"Location": "http://127.0.0.1/private"},
            json={"misleading": "body"},
        )
    )
    private = respx.get("http://127.0.0.1/private").mock(
        return_value=httpx.Response(200, json={"unsafe": True})
    )
    workflow = await _workflow(database)

    await WorkflowExecutor(test_settings, database.session_factory, external_client).execute(
        workflow.id, _plan("GET")
    )

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
    assert redirect.call_count == 1
    assert private.call_count == 0
    assert stored.status == WorkflowStatus.FAILED
    assert step.output_data == {"error": "upstream redirect rejected"}


@respx.mock
async def test_idempotency_enabled_mutation_can_retry(database, test_settings, external_client):
    route = respx.patch("https://mock.api/resource").mock(
        side_effect=[
            httpx.Response(503, json={"error": "warming"}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    workflow = await _workflow(database)
    plan = _plan(
        "PATCH",
        headers={"Idempotency-Key": "operation-123"},
        allow_mutation_retry=True,
    )

    await WorkflowExecutor(test_settings, database.session_factory, external_client).execute(
        workflow.id, plan
    )

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
    assert route.call_count == 2
    assert stored.status == WorkflowStatus.COMPLETED
    assert step.attempt_count == 2
    assert step.retry_policy["mutation_retry_enabled"] is True


@respx.mock
async def test_retry_after_is_bounded_and_attempt_is_persisted_before_sleep(
    database, test_settings, external_client
):
    route = respx.get("https://mock.api/resource").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "999"}, json={"error": "slow"}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    settings = test_settings.model_copy(
        update={"retry_max_wait_seconds": 0.02, "retry_min_wait_seconds": 0.001}
    )
    workflow = await _workflow(database)

    await WorkflowExecutor(settings, database.session_factory, external_client).execute(
        workflow.id, _plan("GET")
    )

    async with database.session_factory() as session:
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
        warnings = list(
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.workflow_id == workflow.id)
                )
            ).scalars()
        )
    assert route.call_count == 2
    assert step.attempt_count == 2
    assert any("waiting 0.020s" in log.message for log in warnings)


@respx.mock
async def test_cancellation_interrupts_retry_sleep(database, test_settings, external_client):
    route = respx.get("https://mock.api/resource").mock(
        return_value=httpx.Response(503, json={"error": "unavailable"})
    )
    settings = test_settings.model_copy(
        update={"retry_min_wait_seconds": 5.0, "retry_max_wait_seconds": 5.0}
    )
    workflow = await _workflow(database)
    task = asyncio.create_task(
        WorkflowExecutor(settings, database.session_factory, external_client).execute(
            workflow.id, _plan("GET")
        )
    )

    for _ in range(100):
        async with database.session_factory() as session:
            step = (
                await session.execute(
                    select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
                )
            ).scalar_one_or_none()
            if step is not None and step.attempt_count == 1:
                stored = await session.get(Workflow, workflow.id)
                stored.status = WorkflowStatus.CANCELLING
                stored.cancellation_requested_at = utc_now()
                session.add(stored)
                await session.commit()
                break
        await asyncio.sleep(0.005)
    else:
        pytest.fail("first retry attempt was not persisted promptly")

    await asyncio.wait_for(task, timeout=1)
    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
    assert route.call_count == 1
    assert stored.status == WorkflowStatus.CANCELLED


@respx.mock
async def test_response_and_request_bodies_are_capped(
    database, test_settings, external_client
):
    route = respx.get("https://mock.api/resource").mock(
        return_value=httpx.Response(200, content=b"x" * 1025)
    )
    response_settings = test_settings.model_copy(update={"max_upstream_response_bytes": 1024})
    response_workflow = await _workflow(database)
    await WorkflowExecutor(
        response_settings, database.session_factory, external_client
    ).execute(response_workflow.id, _plan("GET"))

    post_route = respx.post("https://mock.api/resource").mock(
        return_value=httpx.Response(200, json={"should_not": "happen"})
    )
    request_settings = test_settings.model_copy(update={"max_request_body_bytes": 1024})
    request_workflow = await _workflow(database)
    await WorkflowExecutor(
        request_settings, database.session_factory, external_client
    ).execute(request_workflow.id, _plan("POST", payload={"value": "x" * 1024}))

    async with database.session_factory() as session:
        response_step = (
            await session.execute(
                select(ExecutionStep).where(
                    ExecutionStep.workflow_id == response_workflow.id
                )
            )
        ).scalar_one()
        request_step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == request_workflow.id)
            )
        ).scalar_one()
    assert route.call_count == 1
    assert response_step.output_data["error"] == "upstream response too large"
    assert post_route.call_count == 0
    assert request_step.output_data["error"] == "request body too large"


@respx.mock
async def test_request_and_response_exact_byte_limits_are_allowed(
    database, test_settings, external_client
):
    response_body = b'{"value":"' + (b"x" * (1024 - 12)) + b'"}'
    assert len(response_body) == 1024
    get_route = respx.get("https://mock.api/resource").mock(
        return_value=httpx.Response(200, content=response_body)
    )
    response_settings = test_settings.model_copy(update={"max_upstream_response_bytes": 1024})
    get_workflow = await _workflow(database)
    await WorkflowExecutor(
        response_settings, database.session_factory, external_client
    ).execute(get_workflow.id, _plan("GET"))

    request_payload = {"value": "x" * (1024 - 12)}
    post_route = respx.post("https://mock.api/resource").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    request_settings = test_settings.model_copy(update={"max_request_body_bytes": 1024})
    post_workflow = await _workflow(database)
    await WorkflowExecutor(
        request_settings, database.session_factory, external_client
    ).execute(post_workflow.id, _plan("POST", payload=request_payload))

    async with database.session_factory() as session:
        get_stored = await session.get(Workflow, get_workflow.id)
        post_stored = await session.get(Workflow, post_workflow.id)
    assert get_route.call_count == 1
    assert post_route.call_count == 1
    assert get_stored.status == WorkflowStatus.COMPLETED
    assert post_stored.status == WorkflowStatus.COMPLETED


@respx.mock
async def test_error_bodies_and_audit_messages_are_bounded(
    database, test_settings, external_client
):
    route = respx.get("https://mock.api/resource").mock(
        return_value=httpx.Response(400, text="x" * 500)
    )
    settings = test_settings.model_copy(update={"max_audit_message_length": 100})
    plan_data = _plan("GET").model_dump(mode="json")
    plan_data["steps"][0]["description"] = "long-description-" * 50
    workflow = await _workflow(database)

    await WorkflowExecutor(settings, database.session_factory, external_client).execute(
        workflow.id, WorkflowPlan.model_validate(plan_data)
    )

    async with database.session_factory() as session:
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
        logs = list(
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.workflow_id == workflow.id)
                )
            ).scalars()
        )
    assert route.call_count == 1
    assert len(step.output_data["raw_body"]) == 100
    assert all(len(log.message) <= 100 for log in logs)


async def test_deadline_before_semaphore_acquisition_is_interrupted(database, test_settings):
    request_started = asyncio.Event()
    request_release = asyncio.Event()
    request_count = 0

    async def blocked_response(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        request_started.set()
        await request_release.wait()
        return httpx.Response(200, json={"ok": True}, request=request)

    blocker_settings = test_settings.model_copy(
        update={"max_concurrent_workflows": 1, "workflow_deadline_seconds": 3.0}
    )
    waiting_settings = blocker_settings.model_copy(
        update={"workflow_deadline_seconds": 0.2}
    )
    blocker = await _workflow(database)
    waiting = await _workflow(database)
    async with httpx.AsyncClient(transport=httpx.MockTransport(blocked_response)) as client:
        blocker_task = asyncio.create_task(
            WorkflowExecutor(
                blocker_settings, database.session_factory, client
            ).execute(blocker.id, _plan("GET"))
        )
        try:
            await _require_transport_entry(
                request_started,
                blocker_task,
                diagnostic="semaphore blocker request",
            )
            await WorkflowExecutor(
                waiting_settings, database.session_factory, client
            ).execute(waiting.id, _plan("POST"))
        finally:
            request_release.set()
            await asyncio.wait_for(blocker_task, timeout=2.0)

    async with database.session_factory() as session:
        stored = await session.get(Workflow, waiting.id)
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == waiting.id)
            )
        ).scalar_one_or_none()
        result = await session.get(WorkflowResult, waiting.id)
    assert request_count == 1
    assert stored.status == WorkflowStatus.INTERRUPTED
    assert step is None
    assert result.output_data["error"] == "workflow_deadline_exceeded"


async def test_deadline_during_in_flight_get_is_interrupted(database, test_settings):
    request_started = asyncio.Event()
    request_release = asyncio.Event()
    request_count = 0

    async def blocked_response(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        request_started.set()
        await request_release.wait()
        return httpx.Response(200, json={"too_late": True}, request=request)

    settings = test_settings.model_copy(update={"workflow_deadline_seconds": 0.5})
    workflow = await _workflow(database)
    async with httpx.AsyncClient(transport=httpx.MockTransport(blocked_response)) as client:
        execution_task = asyncio.create_task(
            WorkflowExecutor(settings, database.session_factory, client).execute(
                workflow.id, _plan("GET")
            )
        )
        await _require_transport_entry(
            request_started,
            execution_task,
            diagnostic="in-flight GET deadline request",
        )
        await asyncio.wait_for(execution_task, timeout=2.0)

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
        result = await session.get(WorkflowResult, workflow.id)
    assert request_count == 1
    assert stored.status == WorkflowStatus.INTERRUPTED
    assert step.outcome == "INTERRUPTED"
    assert step.attempt_count == 1
    assert result.output_data["error"] == "workflow_deadline_exceeded"


async def test_deadline_during_mutation_records_unknown_outcome(database, test_settings):
    request_started = asyncio.Event()
    request_release = asyncio.Event()
    request_count = 0

    async def blocked_response(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        request_started.set()
        await request_release.wait()
        return httpx.Response(200, json={"too_late": True}, request=request)

    settings = test_settings.model_copy(update={"workflow_deadline_seconds": 0.5})
    workflow = await _workflow(database)
    async with httpx.AsyncClient(transport=httpx.MockTransport(blocked_response)) as client:
        execution_task = asyncio.create_task(
            WorkflowExecutor(settings, database.session_factory, client).execute(
                workflow.id, _plan("POST")
            )
        )
        await _require_transport_entry(
            request_started,
            execution_task,
            diagnostic="in-flight POST deadline request",
        )
        await asyncio.wait_for(execution_task, timeout=2.0)

    async with database.session_factory() as session:
        stored = await session.get(Workflow, workflow.id)
        step = (
            await session.execute(
                select(ExecutionStep).where(ExecutionStep.workflow_id == workflow.id)
            )
        ).scalar_one()
        result = await session.get(WorkflowResult, workflow.id)
        audit_logs = list(
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.workflow_id == workflow.id)
                )
            ).scalars()
        )
    assert request_started.is_set()
    assert request_count == 1
    assert stored.status == WorkflowStatus.UNKNOWN_OUTCOME
    assert step.outcome == "UNKNOWN_OUTCOME"
    assert step.attempt_count == 1
    assert result.output_data["error"] == "unknown_outcome"
    assert any(
        "mutation result is unknown" in audit.message
        and "request was in flight" in audit.message
        for audit in audit_logs
    )


async def test_process_semaphore_limits_concurrent_workflows(database, test_settings):
    active = 0
    maximum_active = 0
    state_lock = asyncio.Lock()

    async def observed_response(request: httpx.Request) -> httpx.Response:
        nonlocal active, maximum_active
        async with state_lock:
            active += 1
            maximum_active = max(maximum_active, active)
        await asyncio.sleep(0.03)
        async with state_lock:
            active -= 1
        return httpx.Response(200, json={"ok": True}, request=request)

    settings = test_settings.model_copy(update={"max_concurrent_workflows": 1})
    first = await _workflow(database)
    second = await _workflow(database)
    async with httpx.AsyncClient(transport=httpx.MockTransport(observed_response)) as client:
        first_executor = WorkflowExecutor(settings, database.session_factory, client)
        second_executor = WorkflowExecutor(settings, database.session_factory, client)
        await asyncio.gather(
            first_executor.execute(first.id, _plan("GET")),
            second_executor.execute(second.id, _plan("GET")),
        )

    async with database.session_factory() as session:
        first_stored = await session.get(Workflow, first.id)
        second_stored = await session.get(Workflow, second.id)
    assert maximum_active == 1
    assert first_stored.status == WorkflowStatus.COMPLETED
    assert second_stored.status == WorkflowStatus.COMPLETED


async def test_startup_recovery_marks_only_stale_active_workflows(database, test_settings):
    stale_time = utc_now() - timedelta(seconds=120)
    async with database.session_factory() as session:
        stale = Workflow(
            user_prompt="stale",
            status=WorkflowStatus.RUNNING,
            updated_at=stale_time,
            last_heartbeat_at=stale_time,
        )
        stale_pending = Workflow(
            user_prompt="stale pending",
            status=WorkflowStatus.PENDING,
            updated_at=stale_time,
        )
        fresh = Workflow(user_prompt="fresh", status=WorkflowStatus.RUNNING)
        completed = Workflow(
            user_prompt="done", status=WorkflowStatus.COMPLETED, updated_at=stale_time
        )
        session.add_all([stale, stale_pending, fresh, completed])
        await session.commit()

    recovered = await reconcile_stale_workflows(database.session_factory, 30, 120)

    async with database.session_factory() as session:
        stale_stored = await session.get(Workflow, stale.id)
        stale_pending_stored = await session.get(Workflow, stale_pending.id)
        fresh_stored = await session.get(Workflow, fresh.id)
        completed_stored = await session.get(Workflow, completed.id)
        result = await session.get(WorkflowResult, stale.id)
    assert recovered == 2
    assert stale_stored.status == WorkflowStatus.INTERRUPTED
    assert stale_pending_stored.status == WorkflowStatus.INTERRUPTED
    assert fresh_stored.status == WorkflowStatus.RUNNING
    assert completed_stored.status == WorkflowStatus.COMPLETED
    assert result.output_data["error"] == "startup_recovery"
