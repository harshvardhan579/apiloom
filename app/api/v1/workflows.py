from datetime import datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import AliasChoices, BaseModel, Field, field_validator
from sqlalchemy import delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.agent.planner import PlanningError
from app.db.models import (
    AssertionResult,
    AuditLevel,
    AuditLog,
    ExecutionStep,
    Runbook,
    RunbookExecution,
    Workflow,
    WorkflowResult,
    WorkflowStatus,
    utc_now,
)


router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])


class WorkflowCreate(BaseModel):
    prompt: str = Field(
        min_length=1,
        max_length=20_000,
        validation_alias=AliasChoices("prompt", "user_prompt"),
    )

    @field_validator("prompt")
    @classmethod
    def prompt_must_contain_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("prompt must contain non-whitespace text")
        return value


class AssertionResultRead(BaseModel):
    id: UUID
    assertion_order: int
    path: str
    operator: str
    expected: Any
    actual: Any
    passed: bool
    message: str
    timestamp: datetime


class ExecutionStepRead(BaseModel):
    id: UUID
    step_order: int
    method: str
    url: str
    headers: dict[str, Any]
    payload: dict[str, Any]
    response_status: int | None
    output_data: dict[str, Any]
    attempt_count: int
    outcome: str | None
    retry_policy: dict[str, Any]
    assertions: list[AssertionResultRead] = Field(default_factory=list)


class RunbookContextRead(BaseModel):
    runbook_id: UUID
    runbook_name: str
    input_values: dict[str, Any]


class WorkflowRead(BaseModel):
    id: UUID
    user_prompt: str
    status: WorkflowStatus
    created_at: datetime
    updated_at: datetime
    last_heartbeat_at: datetime | None = None
    cancellation_requested_at: datetime | None = None
    steps: list[ExecutionStepRead]
    result: dict[str, Any] | None = None
    runbook_context: RunbookContextRead | None = None


class WorkflowSummaryRead(BaseModel):
    id: UUID
    user_prompt: str
    status: WorkflowStatus
    created_at: datetime
    updated_at: datetime
    last_heartbeat_at: datetime | None = None
    step_count: int


class AuditLogRead(BaseModel):
    id: UUID
    workflow_id: UUID
    step_id: UUID | None
    level: AuditLevel
    message: str
    timestamp: datetime


class PurgeRequest(BaseModel):
    older_than_days: int | None = Field(default=None, ge=1, le=3_650)


class PurgeResponse(BaseModel):
    deleted_workflows: int


async def get_session(request: Request):
    async with request.app.state.database.session_factory() as session:
        yield session


SessionDependency = Annotated[AsyncSession, Depends(get_session)]


async def build_workflow_read(
    session: AsyncSession,
    workflow: Workflow,
    *,
    include_steps: bool = True,
) -> WorkflowRead:
    """Build the complete, backwards-compatible workflow representation."""

    steps: list[ExecutionStep] = []
    assertions_by_step: dict[UUID, list[AssertionResultRead]] = {}
    if include_steps:
        step_result = await session.execute(
            select(ExecutionStep)
            .where(ExecutionStep.workflow_id == workflow.id)
            .order_by(ExecutionStep.step_order)
        )
        steps = list(step_result.scalars().all())
        if steps:
            assertion_result = await session.execute(
                select(AssertionResult)
                .where(AssertionResult.workflow_id == workflow.id)
                .order_by(AssertionResult.assertion_order, AssertionResult.id)
            )
            for assertion in assertion_result.scalars().all():
                assertions_by_step.setdefault(assertion.step_id, []).append(
                    AssertionResultRead.model_validate(assertion, from_attributes=True)
                )

    stored_result = await session.get(WorkflowResult, workflow.id)
    context_result = await session.execute(
        select(RunbookExecution, Runbook)
        .join(Runbook, Runbook.id == RunbookExecution.runbook_id)
        .where(RunbookExecution.workflow_id == workflow.id)
    )
    context_row = context_result.first()
    runbook_context = None
    if context_row is not None:
        association, runbook = context_row
        runbook_context = RunbookContextRead(
            runbook_id=runbook.id,
            runbook_name=runbook.name,
            input_values=association.input_values,
        )

    step_reads: list[ExecutionStepRead] = []
    for step in steps:
        step_read = ExecutionStepRead.model_validate(step, from_attributes=True)
        step_read.assertions = assertions_by_step.get(step.id, [])
        step_reads.append(step_read)

    return WorkflowRead(
        id=workflow.id,
        user_prompt=workflow.user_prompt,
        status=workflow.status,
        created_at=workflow.created_at,
        updated_at=workflow.updated_at,
        last_heartbeat_at=workflow.last_heartbeat_at,
        cancellation_requested_at=workflow.cancellation_requested_at,
        steps=step_reads,
        result=stored_result.output_data if stored_result is not None else None,
        runbook_context=runbook_context,
    )


async def _fail_workflow(request: Request, workflow_id: UUID, message: str) -> None:
    async with request.app.state.database.session_factory() as session:
        workflow = await session.get(Workflow, workflow_id)
        if workflow is None:
            return
        workflow.status = WorkflowStatus.FAILED
        workflow.updated_at = utc_now()
        session.add(workflow)
        session.add(
            AuditLog(
                workflow_id=workflow_id,
                level=AuditLevel.ERROR,
                message=" ".join(message.split())[: request.app.state.settings.max_audit_message_length],
            )
        )
        await session.commit()


async def run_workflow(request: Request, workflow_id: UUID, prompt: str) -> None:
    """Background entry point. Errors are converted to persisted terminal states."""

    try:
        plan = await request.app.state.planner.plan(prompt)
    except PlanningError as exc:
        await _fail_workflow(request, workflow_id, f"Workflow planning failed: {exc}")
        return
    except Exception as exc:
        await _fail_workflow(request, workflow_id, f"Unexpected planning failure: {exc}")
        return

    try:
        await request.app.state.executor.execute(workflow_id, plan)
    except Exception as exc:
        # The executor is defensive, but this final guard ensures background tasks never leak.
        await _fail_workflow(request, workflow_id, f"Unexpected execution failure: {exc}")


@router.post("", response_model=WorkflowRead, status_code=status.HTTP_202_ACCEPTED)
async def create_workflow(
    body: WorkflowCreate,
    request: Request,
) -> WorkflowRead:
    del body, request
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail=(
            "Direct prompt execution is disabled. Create a reviewed runbook through "
            "/api/v1/runbooks/preview, save it, resolve an exact request preview, and execute "
            "with the returned preview token."
        ),
    )


@router.get("", response_model=list[WorkflowSummaryRead])
async def list_workflows(session: SessionDependency) -> list[WorkflowSummaryRead]:
    result = await session.execute(
        select(Workflow, func.count(ExecutionStep.id).label("step_count"))
        .outerjoin(ExecutionStep, ExecutionStep.workflow_id == Workflow.id)
        .group_by(Workflow.id)
        .order_by(Workflow.created_at.desc())
        .limit(25)
    )
    return [
        WorkflowSummaryRead(
            id=workflow.id,
            user_prompt=workflow.user_prompt,
            status=workflow.status,
            created_at=workflow.created_at,
            updated_at=workflow.updated_at,
            last_heartbeat_at=workflow.last_heartbeat_at,
            step_count=step_count,
        )
        for workflow, step_count in result.all()
    ]


@router.post("/purge", response_model=PurgeResponse)
async def purge_workflows(
    body: PurgeRequest,
    request: Request,
    session: SessionDependency,
) -> PurgeResponse:
    days = body.older_than_days or request.app.state.settings.retention_days
    cutoff = utc_now() - timedelta(days=days)
    terminal = [
        WorkflowStatus.COMPLETED,
        WorkflowStatus.FAILED,
        WorkflowStatus.CANCELLED,
        WorkflowStatus.INTERRUPTED,
        WorkflowStatus.UNKNOWN_OUTCOME,
    ]
    ids_result = await session.execute(
        select(Workflow.id).where(Workflow.updated_at < cutoff, Workflow.status.in_(terminal))
    )
    workflow_ids = list(ids_result.scalars().all())
    if workflow_ids:
        await session.execute(
            delete(RunbookExecution).where(RunbookExecution.workflow_id.in_(workflow_ids))
        )
        await session.execute(delete(Workflow).where(Workflow.id.in_(workflow_ids)))
        await session.commit()
    return PurgeResponse(deleted_workflows=len(workflow_ids))


@router.post("/{workflow_id}/cancel", response_model=WorkflowRead)
async def cancel_workflow(
    workflow_id: UUID,
    session: SessionDependency,
) -> WorkflowRead:
    workflow = await session.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    if workflow.status in {
        WorkflowStatus.COMPLETED,
        WorkflowStatus.FAILED,
        WorkflowStatus.CANCELLED,
        WorkflowStatus.INTERRUPTED,
        WorkflowStatus.UNKNOWN_OUTCOME,
    }:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Workflow is already terminal")
    workflow.cancellation_requested_at = utc_now()
    workflow.status = WorkflowStatus.CANCELLING
    workflow.updated_at = utc_now()
    session.add(workflow)
    session.add(AuditLog(workflow_id=workflow.id, level=AuditLevel.WARN, message="Cancellation requested"))
    await session.commit()
    await session.refresh(workflow)
    return await build_workflow_read(session, workflow)


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(workflow_id: UUID, session: SessionDependency) -> Response:
    workflow = await session.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    if workflow.status in {WorkflowStatus.PENDING, WorkflowStatus.RUNNING, WorkflowStatus.CANCELLING}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cancel active workflow before deletion")
    await session.execute(delete(RunbookExecution).where(RunbookExecution.workflow_id == workflow_id))
    await session.delete(workflow)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{workflow_id}", response_model=WorkflowRead)
async def read_workflow(workflow_id: UUID, session: SessionDependency) -> WorkflowRead:
    workflow = await session.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    return await build_workflow_read(session, workflow)


@router.get("/{workflow_id}/logs", response_model=list[AuditLogRead])
async def read_workflow_logs(workflow_id: UUID, session: SessionDependency) -> list[AuditLogRead]:
    if await session.get(Workflow, workflow_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    result = await session.execute(
        select(AuditLog)
        .where(AuditLog.workflow_id == workflow_id)
        .order_by(AuditLog.timestamp, AuditLog.id)
    )
    return [
        AuditLogRead.model_validate(log, from_attributes=True)
        for log in result.scalars().all()
    ]
