from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import AliasChoices, BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.agent.planner import PlanningError
from app.db.models import AuditLevel, AuditLog, ExecutionStep, Workflow, WorkflowStatus, utc_now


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


class ExecutionStepRead(BaseModel):
    id: UUID
    step_order: int
    method: str
    url: str
    headers: dict[str, Any]
    payload: dict[str, Any]
    response_status: int | None
    output_data: dict[str, Any]


class WorkflowRead(BaseModel):
    id: UUID
    user_prompt: str
    status: WorkflowStatus
    created_at: datetime
    updated_at: datetime
    steps: list[ExecutionStepRead]


class AuditLogRead(BaseModel):
    id: UUID
    workflow_id: UUID
    step_id: UUID | None
    level: AuditLevel
    message: str
    timestamp: datetime


async def get_session(request: Request):
    async with request.app.state.database.session_factory() as session:
        yield session


SessionDependency = Annotated[AsyncSession, Depends(get_session)]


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
                message=message,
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
    background_tasks: BackgroundTasks,
    request: Request,
    session: SessionDependency,
) -> WorkflowRead:
    workflow = Workflow(user_prompt=body.prompt)
    session.add(workflow)
    # Establish the parent row before its audit record. PostgreSQL enforces the
    # foreign key immediately and SQLAlchemy cannot infer ordering without an
    # ORM relationship between these independently added objects.
    await session.flush()
    session.add(AuditLog(workflow_id=workflow.id, message="Workflow accepted"))
    await session.commit()
    await session.refresh(workflow)
    background_tasks.add_task(run_workflow, request, workflow.id, workflow.user_prompt)
    return WorkflowRead(
        id=workflow.id,
        user_prompt=workflow.user_prompt,
        status=workflow.status,
        created_at=workflow.created_at,
        updated_at=workflow.updated_at,
        steps=[],
    )


@router.get("/{workflow_id}", response_model=WorkflowRead)
async def read_workflow(workflow_id: UUID, session: SessionDependency) -> WorkflowRead:
    workflow = await session.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    result = await session.execute(
        select(ExecutionStep)
        .where(ExecutionStep.workflow_id == workflow_id)
        .order_by(ExecutionStep.step_order)
    )
    steps = list(result.scalars().all())
    return WorkflowRead(
        id=workflow.id,
        user_prompt=workflow.user_prompt,
        status=workflow.status,
        created_at=workflow.created_at,
        updated_at=workflow.updated_at,
        steps=[ExecutionStepRead.model_validate(step, from_attributes=True) for step in steps],
    )


@router.get("/{workflow_id}/logs", response_model=list[AuditLogRead])
async def read_workflow_logs(workflow_id: UUID, session: SessionDependency) -> list[AuditLogRead]:
    if await session.get(Workflow, workflow_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    result = await session.execute(
        select(AuditLog)
        .where(AuditLog.workflow_id == workflow_id)
        .order_by(AuditLog.timestamp, AuditLog.id)
    )
    return [AuditLogRead.model_validate(log, from_attributes=True) for log in result.scalars().all()]
