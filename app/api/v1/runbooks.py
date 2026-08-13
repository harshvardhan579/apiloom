from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
from typing import Annotated, Any
from urllib.parse import urlparse
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.agent.planner import JsonScalar, PlanningError, WorkflowPlan
from app.agent.preview import resolve_request
from app.agent.validation import enforce_plan_limits
from app.api.v1.connections import ConnectionRead
from app.api.v1.workflows import WorkflowRead, _fail_workflow, build_workflow_read, get_session
from app.core.crypto import ConnectionEncryptionError, decrypt_secret, request_origin
from app.core.outbound_policy import OutboundPolicyError, validate_headers, validate_url_template
from app.db.models import (
    AuditLog,
    Connection,
    ConnectionAuthType,
    ExecutionStep,
    PlanPreviewGrant,
    Runbook,
    RunbookConnectionBinding,
    RunbookExecution,
    Workflow,
    WorkflowResult,
    WorkflowStatus,
    utc_now,
)


router = APIRouter(prefix="/api/v1/runbooks", tags=["runbooks"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]
MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class PreviewRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=20_000)

    @field_validator("prompt")
    @classmethod
    def prompt_must_contain_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("prompt must contain non-whitespace text")
        return value


class RiskMetadata(BaseModel):
    requires_confirmation: bool
    methods: list[str]
    domains: list[str]
    mutating_steps: list[int]


class PreviewResponse(BaseModel):
    source_prompt: str
    plan: WorkflowPlan
    risk: RiskMetadata


class RunbookCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2_000)
    source_prompt: str = Field(min_length=1, max_length=20_000)
    plan: WorkflowPlan
    is_favorite: bool = False
    connection_ids: list[UUID] = Field(default_factory=list)

    @field_validator("name", "source_prompt")
    @classmethod
    def required_text_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("value must contain non-whitespace text")
        return value

    @field_validator("description")
    @classmethod
    def trim_description(cls, value: str) -> str:
        return value.strip()


class RunbookUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    is_favorite: bool | None = None
    connection_ids: list[UUID] | None = None

    @field_validator("name")
    @classmethod
    def trim_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("name must contain non-whitespace text")
        return value

    @field_validator("description")
    @classmethod
    def trim_optional_description(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else value

    @model_validator(mode="after")
    def update_must_contain_a_supported_field(self) -> "RunbookUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one runbook metadata field is required")
        if any(getattr(self, field_name) is None for field_name in self.model_fields_set):
            raise ValueError("runbook metadata fields may not be null")
        return self


class RunbookExecute(BaseModel):
    inputs: dict[str, JsonScalar] = Field(default_factory=dict)
    preview_token: UUID | None = None


class SavedPreviewRequest(BaseModel):
    inputs: dict[str, JsonScalar] = Field(default_factory=dict)


class ResolvedStepPreview(BaseModel):
    step_order: int
    method: str
    origin: str
    template_url: str
    resolved_url: str
    query: list[dict[str, str]]
    headers: dict[str, Any]
    payload: dict[str, Any]
    value_sources: list[dict[str, str]]
    retry_policy: dict[str, Any]
    connection: dict[str, Any] | None
    assertions: list[dict[str, Any]]
    administrator_private_exception: bool = False


class SavedPreviewResponse(BaseModel):
    preview_token: UUID
    plan_revision: str
    input_digest: str
    connection_versions: dict[str, int]
    requires_confirmation: bool
    steps: list[ResolvedStepPreview]
    cross_origin_flows: list[dict[str, Any]]


class RunbookRead(BaseModel):
    id: UUID
    name: str
    description: str
    source_prompt: str
    plan: WorkflowPlan | None
    is_favorite: bool
    created_at: datetime
    updated_at: datetime
    input_count: int
    step_count: int
    methods: list[str]
    domains: list[str]
    requires_confirmation: bool
    mutating_steps: list[int]
    last_execution_status: WorkflowStatus | None = None
    last_executed_at: datetime | None = None
    connections: list[ConnectionRead] = Field(default_factory=list)
    needs_repair: bool = False
    repair_diagnostic: str | None = None


class RunbookExecutionRead(BaseModel):
    workflow_id: UUID
    status: WorkflowStatus
    input_values: dict[str, JsonScalar]
    created_at: datetime
    updated_at: datetime
    duration_ms: int | None
    step_count: int
    result: dict[str, Any] | None


class RunbookExport(BaseModel):
    schema_version: int = 1
    export_kind: str = "connection-free"
    privacy_warning: str = (
        "Connection credentials, runtime inputs, outputs, and audit history are excluded. "
        "Source prompts and literal plan values may still contain sensitive text."
    )
    name: str
    description: str
    source_prompt: str
    plan: WorkflowPlan


def plan_risk(plan: WorkflowPlan) -> RiskMetadata:
    methods: list[str] = []
    domains: list[str] = []
    mutating_steps: list[int] = []
    for step in plan.steps:
        method = step.method.value if hasattr(step.method, "value") else str(step.method)
        if method not in methods:
            methods.append(method)
        domain = urlparse(step.url).hostname
        if domain and domain not in domains:
            domains.append(domain)
        if method in MUTATING_METHODS:
            mutating_steps.append(step.step_order)
    return RiskMetadata(
        requires_confirmation=bool(mutating_steps),
        methods=methods,
        domains=domains,
        mutating_steps=mutating_steps,
    )


async def validate_plan_request_policy(plan: WorkflowPlan, request: Request) -> None:
    try:
        for step in plan.steps:
            validate_url_template(step.url)
            validate_headers(step.headers)
            await request.app.state.outbound_policy.validate_url(
                re.sub(r"\{\{.*?\}\}", "template-value", step.url)
            )
    except OutboundPolicyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


def _runbook_read(
    runbook: Runbook,
    *,
    last_status: WorkflowStatus | None = None,
    last_executed_at: datetime | None = None,
    connections: list[Connection] | None = None,
) -> RunbookRead:
    try:
        plan = WorkflowPlan.model_validate(runbook.plan_json)
    except ValueError:
        return RunbookRead(
            id=runbook.id,
            name=runbook.name,
            description=runbook.description,
            source_prompt=runbook.source_prompt,
            plan=None,
            is_favorite=runbook.is_favorite,
            created_at=runbook.created_at,
            updated_at=runbook.updated_at,
            input_count=0,
            step_count=0,
            methods=[],
            domains=[],
            requires_confirmation=False,
            mutating_steps=[],
            last_execution_status=last_status,
            last_executed_at=last_executed_at,
            connections=[
                ConnectionRead.model_validate(connection, from_attributes=True)
                for connection in (connections or [])
            ],
            needs_repair=True,
            repair_diagnostic=(
                "Stored runbook plan failed validation. Apply pending database migrations "
                "or repair this runbook before previewing, exporting, or executing it."
            ),
        )
    risk = plan_risk(plan)
    return RunbookRead(
        id=runbook.id,
        name=runbook.name,
        description=runbook.description,
        source_prompt=runbook.source_prompt,
        plan=plan,
        is_favorite=runbook.is_favorite,
        created_at=runbook.created_at,
        updated_at=runbook.updated_at,
        input_count=len(plan.inputs),
        step_count=len(plan.steps),
        methods=risk.methods,
        domains=risk.domains,
        requires_confirmation=risk.requires_confirmation,
        mutating_steps=risk.mutating_steps,
        last_execution_status=last_status,
        last_executed_at=last_executed_at,
        connections=[
            ConnectionRead.model_validate(connection, from_attributes=True)
            for connection in (connections or [])
        ],
    )


def _persisted_plan_or_conflict(runbook: Runbook) -> WorkflowPlan:
    try:
        return WorkflowPlan.model_validate(runbook.plan_json)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Stored runbook plan failed validation. Apply pending database migrations "
                "or repair this runbook before using this operation."
            ),
        ) from exc


def _plan_origins(plan: WorkflowPlan) -> set[str]:
    return {request_origin(step.url) for step in plan.steps}


async def _connections_by_ids(
    session: AsyncSession,
    connection_ids: list[UUID],
    plan: WorkflowPlan,
) -> list[Connection]:
    if len(connection_ids) != len(set(connection_ids)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="connection_ids must not contain duplicates",
        )
    if not connection_ids:
        return []
    result = await session.execute(select(Connection).where(Connection.id.in_(connection_ids)))
    by_id = {connection.id: connection for connection in result.scalars().all()}
    missing = [str(connection_id) for connection_id in connection_ids if connection_id not in by_id]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Unknown connection IDs: " + ", ".join(missing),
        )
    connections = [by_id[connection_id] for connection_id in connection_ids]
    origins = [connection.allowed_origin for connection in connections]
    duplicates = sorted(origin for origin in set(origins) if origins.count(origin) > 1)
    if duplicates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Only one connection may be bound per origin: " + ", ".join(duplicates),
        )
    plan_origins = _plan_origins(plan)
    unmatched = sorted(set(origins) - plan_origins)
    if unmatched:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Connection origins must occur in the runbook plan: " + ", ".join(unmatched),
        )
    return connections


async def _bound_connections(session: AsyncSession, runbook_id: UUID) -> list[Connection]:
    result = await session.execute(
        select(Connection)
        .join(
            RunbookConnectionBinding,
            RunbookConnectionBinding.connection_id == Connection.id,
        )
        .where(RunbookConnectionBinding.runbook_id == runbook_id)
        .order_by(Connection.name, Connection.id)
    )
    return list(result.scalars().all())


async def _replace_bindings(
    session: AsyncSession,
    runbook_id: UUID,
    connections: list[Connection],
) -> None:
    await session.execute(
        delete(RunbookConnectionBinding).where(RunbookConnectionBinding.runbook_id == runbook_id)
    )
    session.add_all(
        [
            RunbookConnectionBinding(runbook_id=runbook_id, connection_id=connection.id)
            for connection in connections
        ]
    )


async def _latest_executions(
    session: AsyncSession, runbook_ids: list[UUID]
) -> dict[UUID, tuple[WorkflowStatus, datetime]]:
    if not runbook_ids:
        return {}
    result = await session.execute(
        select(RunbookExecution, Workflow)
        .join(Workflow, Workflow.id == RunbookExecution.workflow_id)
        .where(RunbookExecution.runbook_id.in_(runbook_ids))
        .order_by(RunbookExecution.runbook_id, RunbookExecution.created_at.desc())
    )
    latest: dict[UUID, tuple[WorkflowStatus, datetime]] = {}
    for association, workflow in result.all():
        latest.setdefault(association.runbook_id, (workflow.status, association.created_at))
    return latest


async def _execute_saved_plan(
    request: Request,
    workflow_id: UUID,
    plan: WorkflowPlan,
    run_inputs: dict[str, JsonScalar],
    origin_headers: dict[str, dict[str, str]],
) -> None:
    try:
        await request.app.state.executor.execute(
            workflow_id,
            plan,
            run_inputs=run_inputs,
            origin_headers=origin_headers,
        )
    except ConnectionEncryptionError:
        await _fail_workflow(
            request,
            workflow_id,
            "Runbook connection credentials could not be decrypted",
        )
    except Exception:
        await _fail_workflow(request, workflow_id, "Unexpected saved-runbook execution failure")
    finally:
        for headers in origin_headers.values():
            headers.clear()
        origin_headers.clear()


def _ephemeral_origin_headers(
    request: Request,
    connections: list[Connection],
) -> dict[str, dict[str, str]]:
    headers: dict[str, dict[str, str]] = {}
    for connection in connections:
        if connection.allowed_origin in headers:
            raise ValueError(f"multiple bound connections claim origin {connection.allowed_origin}")
        secret = decrypt_secret(
            connection.encrypted_secret,
            request.app.state.settings.connection_encryption_key,
        )
        if connection.auth_type == ConnectionAuthType.BEARER:
            headers[connection.allowed_origin] = {"Authorization": f"Bearer {secret}"}
        elif connection.header_name:
            headers[connection.allowed_origin] = {connection.header_name: secret}
        else:
            raise ValueError("API-key connection is missing its header name")
    return headers


@router.post("/preview", response_model=PreviewResponse)
async def preview_runbook(body: PreviewRequest, request: Request) -> PreviewResponse:
    try:
        plan = await request.app.state.planner.plan(body.prompt)
    except PlanningError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    await validate_plan_request_policy(plan, request)
    return PreviewResponse(source_prompt=body.prompt, plan=plan, risk=plan_risk(plan))


@router.post("", response_model=RunbookRead, status_code=status.HTTP_201_CREATED)
async def create_runbook(
    body: RunbookCreate,
    request: Request,
    session: SessionDependency,
) -> RunbookRead:
    # Parsing the request into RunbookCreate already revalidates WorkflowPlan. Dump
    # JSON-compatible values so plan_json is the portable execution boundary.
    enforce_plan_limits(body.plan, request.app.state.settings)
    await validate_plan_request_policy(body.plan, request)
    plan_json = body.plan.model_dump(mode="json")
    connections = await _connections_by_ids(session, body.connection_ids, body.plan)
    runbook = Runbook(
        name=body.name,
        description=body.description,
        source_prompt=body.source_prompt,
        plan_json=plan_json,
        is_favorite=body.is_favorite,
    )
    session.add(runbook)
    await session.flush()
    await _replace_bindings(session, runbook.id, connections)
    await session.commit()
    await session.refresh(runbook)
    return _runbook_read(runbook, connections=connections)


def _input_digest(values: dict[str, JsonScalar]) -> str:
    serialized = json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@router.post("/{runbook_id}/preview", response_model=SavedPreviewResponse)
async def preview_saved_runbook(
    runbook_id: UUID,
    body: SavedPreviewRequest,
    request: Request,
    session: SessionDependency,
) -> SavedPreviewResponse:
    runbook = await session.get(Runbook, runbook_id)
    if runbook is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Runbook not found")
    try:
        plan = _persisted_plan_or_conflict(runbook)
        enforce_plan_limits(plan, request.app.state.settings)
        await validate_plan_request_policy(plan, request)
        run_inputs = plan.resolve_inputs(body.inputs)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    connections = await _bound_connections(session, runbook_id)
    by_origin = {connection.allowed_origin: connection for connection in connections}
    connection_versions = {str(connection.id): connection.version for connection in connections}
    previews: list[ResolvedStepPreview] = []
    flows: list[dict[str, Any]] = []
    step_origins = {step.step_order: request_origin(step.url) for step in plan.steps}
    for step in plan.steps:
        origin = step_origins[step.step_order]
        connection = by_origin.get(origin)
        injected = {}
        connection_read = None
        if connection is not None:
            injected = {
                "Authorization"
                if connection.auth_type == ConnectionAuthType.BEARER
                else str(connection.header_name): "[REDACTED]"
            }
            connection_read = {
                "id": str(connection.id),
                "name": connection.name,
                "origin": connection.allowed_origin,
                "version": connection.version,
            }
        try:
            resolved = resolve_request(step, run_inputs, injected_headers=injected)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc
        for dependency in step.depends_on:
            source_origin = step_origins[dependency]
            if source_origin != origin:
                flows.append(
                    {
                        "from_step": dependency,
                        "from_origin": source_origin,
                        "to_step": step.step_order,
                        "to_origin": origin,
                        "warning": "Data from one origin will be sent to another origin",
                    }
                )
        previews.append(
            ResolvedStepPreview(
                step_order=step.step_order,
                method=step.method.value,
                origin=origin,
                template_url=resolved.template_url,
                resolved_url=resolved.resolved_url,
                query=resolved.query,
                headers=resolved.headers,
                payload=resolved.payload,
                value_sources=resolved.value_sources,
                retry_policy={
                    "safe_method": step.method.value in {"GET", "HEAD", "OPTIONS"},
                    "allow_mutation_retry": step.allow_mutation_retry,
                    "declared_idempotent": step.idempotent,
                    "max_attempts": request.app.state.settings.max_retry_attempts,
                },
                connection=connection_read,
                assertions=[assertion.model_dump(mode="json") for assertion in step.assertions],
                administrator_private_exception=origin
                in request.app.state.settings.private_origin_list,
            )
        )
    now = utc_now()
    grant = PlanPreviewGrant(
        runbook_id=runbook.id,
        plan_revision=runbook.plan_revision,
        input_digest=_input_digest(run_inputs),
        connection_versions=connection_versions,
        expires_at=now + timedelta(seconds=request.app.state.settings.preview_token_ttl_seconds),
    )
    session.add(grant)
    await session.commit()
    return SavedPreviewResponse(
        preview_token=grant.id,
        plan_revision=grant.plan_revision,
        input_digest=grant.input_digest,
        connection_versions=connection_versions,
        requires_confirmation=plan_risk(plan).requires_confirmation,
        steps=previews,
        cross_origin_flows=flows,
    )


@router.get("", response_model=list[RunbookRead])
async def list_runbooks(session: SessionDependency) -> list[RunbookRead]:
    result = await session.execute(
        select(Runbook).order_by(Runbook.is_favorite.desc(), Runbook.updated_at.desc())
    )
    runbooks = list(result.scalars().all())
    latest = await _latest_executions(session, [runbook.id for runbook in runbooks])
    reads: list[RunbookRead] = []
    for runbook in runbooks:
        reads.append(
            _runbook_read(
                runbook,
                last_status=latest.get(runbook.id, (None, None))[0],
                last_executed_at=latest.get(runbook.id, (None, None))[1],
                connections=await _bound_connections(session, runbook.id),
            )
        )
    return reads


@router.get("/{runbook_id}", response_model=RunbookRead)
async def read_runbook(runbook_id: UUID, session: SessionDependency) -> RunbookRead:
    runbook = await session.get(Runbook, runbook_id)
    if runbook is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Runbook not found")
    latest = await _latest_executions(session, [runbook_id])
    metadata = latest.get(runbook_id)
    return _runbook_read(
        runbook,
        last_status=metadata[0] if metadata else None,
        last_executed_at=metadata[1] if metadata else None,
        connections=await _bound_connections(session, runbook_id),
    )


@router.patch("/{runbook_id}", response_model=RunbookRead)
async def update_runbook(
    runbook_id: UUID, body: RunbookUpdate, session: SessionDependency
) -> RunbookRead:
    runbook = await session.get(Runbook, runbook_id)
    if runbook is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Runbook not found")
    connections: list[Connection] | None = None
    if body.connection_ids is not None:
        plan = _persisted_plan_or_conflict(runbook)
        connections = await _connections_by_ids(session, body.connection_ids, plan)
        await _replace_bindings(session, runbook_id, connections)
    for field_name in body.model_fields_set - {"connection_ids"}:
        setattr(runbook, field_name, getattr(body, field_name))
    runbook.updated_at = utc_now()
    session.add(runbook)
    await session.commit()
    await session.refresh(runbook)
    latest = await _latest_executions(session, [runbook_id])
    metadata = latest.get(runbook_id)
    return _runbook_read(
        runbook,
        last_status=metadata[0] if metadata else None,
        last_executed_at=metadata[1] if metadata else None,
        connections=(
            connections
            if connections is not None
            else await _bound_connections(session, runbook_id)
        ),
    )


@router.delete("/{runbook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_runbook(runbook_id: UUID, session: SessionDependency) -> Response:
    runbook = await session.get(Runbook, runbook_id)
    if runbook is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Runbook not found")
    await session.execute(delete(RunbookExecution).where(RunbookExecution.runbook_id == runbook_id))
    await session.execute(
        delete(RunbookConnectionBinding).where(RunbookConnectionBinding.runbook_id == runbook_id)
    )
    await session.delete(runbook)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{runbook_id}/executions", response_model=list[RunbookExecutionRead])
async def list_runbook_executions(
    runbook_id: UUID,
    session: SessionDependency,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunbookExecutionRead]:
    if await session.get(Runbook, runbook_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Runbook not found")
    result = await session.execute(
        select(RunbookExecution, Workflow)
        .join(Workflow, Workflow.id == RunbookExecution.workflow_id)
        .where(RunbookExecution.runbook_id == runbook_id)
        .order_by(RunbookExecution.created_at.desc(), RunbookExecution.id.desc())
        .limit(limit)
    )
    history: list[RunbookExecutionRead] = []
    for association, workflow in result.all():
        # Count execution steps separately; this remains cheap for the bounded
        # local-first history endpoint and works consistently on SQLite/Postgres.
        step_count = await session.scalar(
            select(func.count(ExecutionStep.id)).where(ExecutionStep.workflow_id == workflow.id)
        )
        stored_result = await session.get(WorkflowResult, workflow.id)
        duration_ms = None
        if workflow.status in {WorkflowStatus.COMPLETED, WorkflowStatus.FAILED}:
            duration_ms = max(
                0,
                int((workflow.updated_at - workflow.created_at).total_seconds() * 1_000),
            )
        history.append(
            RunbookExecutionRead(
                workflow_id=workflow.id,
                status=workflow.status,
                input_values=association.input_values,
                created_at=workflow.created_at,
                updated_at=workflow.updated_at,
                duration_ms=duration_ms,
                step_count=int(step_count or 0),
                result=stored_result.output_data if stored_result is not None else None,
            )
        )
    return history


@router.get("/{runbook_id}/export", response_model=RunbookExport)
async def export_runbook(runbook_id: UUID, session: SessionDependency) -> RunbookExport:
    runbook = await session.get(Runbook, runbook_id)
    if runbook is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Runbook not found")
    plan = _persisted_plan_or_conflict(runbook)
    suspicious = re.compile(
        r"(?:^|[-_])(?:authorization|api[-_]?key|token|password|secret|credential)(?:$|[-_])",
        re.IGNORECASE,
    )
    secret_value = re.compile(
        r"(?:sk-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9]{20,}|"
        r"(?:api[-_]?key|token|password|secret|credential)\s*[:=]\s*\S+)",
        re.IGNORECASE,
    )

    def likely_secret(value: Any, key: str = "") -> bool:
        if suspicious.search(key) and value not in {None, "", "[REDACTED]"}:
            return True
        if isinstance(value, dict):
            return any(likely_secret(item, str(name)) for name, item in value.items())
        if isinstance(value, list):
            return any(likely_secret(item, key) for item in value)
        return isinstance(value, str) and secret_value.search(value) is not None

    for step in plan.steps:
        if likely_secret(step.headers) or likely_secret(step.payload):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Connection-free export rejected a likely literal secret in the plan",
            )
    return RunbookExport(
        name=runbook.name,
        description=runbook.description,
        source_prompt=runbook.source_prompt,
        plan=plan,
    )


@router.post(
    "/{runbook_id}/execute",
    response_model=WorkflowRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def execute_runbook(
    runbook_id: UUID,
    body: RunbookExecute,
    background_tasks: BackgroundTasks,
    request: Request,
    session: SessionDependency,
) -> WorkflowRead:
    runbook = await session.get(Runbook, runbook_id)
    if runbook is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Runbook not found")

    # Stored JSON is deliberately distrusted and validated at the execution edge.
    try:
        plan = _persisted_plan_or_conflict(runbook)
        run_inputs = plan.resolve_inputs(body.inputs)
        enforce_plan_limits(plan, request.app.state.settings)
        await validate_plan_request_policy(plan, request)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    risk = plan_risk(plan)
    connections = await _bound_connections(session, runbook_id)
    connection_versions = {str(connection.id): connection.version for connection in connections}
    input_digest = _input_digest(run_inputs)
    grant: PlanPreviewGrant | None = None
    if body.preview_token is not None:
        grant = await session.get(PlanPreviewGrant, body.preview_token)
    if risk.requires_confirmation:
        if grant is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Mutation execution requires the preview token returned by exact request review",
            )
        grant_expiry = grant.expires_at
        if grant_expiry.tzinfo is None:
            grant_expiry = grant_expiry.replace(tzinfo=timezone.utc)
        if (
            grant.runbook_id != runbook.id
            or grant.plan_revision != runbook.plan_revision
            or grant.input_digest != input_digest
            or grant.connection_versions != connection_versions
            or grant.consumed_at is not None
            or grant_expiry <= utc_now()
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Preview approval is stale, consumed, expired, or does not match this exact request",
            )
    origins = [connection.allowed_origin for connection in connections]
    duplicate_origins = sorted(origin for origin in set(origins) if origins.count(origin) > 1)
    if duplicate_origins:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Multiple bound connections claim the same origin: "
            + ", ".join(duplicate_origins),
        )
    unmatched_origins = sorted(set(origins) - _plan_origins(plan))
    if unmatched_origins:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A bound connection no longer matches the stored plan: "
            + ", ".join(unmatched_origins),
        )
    try:
        preflight_headers = _ephemeral_origin_headers(request, connections)
    except ConnectionEncryptionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Connection decryption is unavailable. Configure a valid "
                "APILOOM_CONNECTION_ENCRYPTION_KEY and restart APILoom."
            ),
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    finally:
        pass

    if grant is not None:
        grant.consumed_at = utc_now()
        session.add(grant)

    workflow = Workflow(user_prompt=f"{runbook.name}: {runbook.source_prompt}")
    session.add(workflow)
    await session.flush()
    session.add(AuditLog(workflow_id=workflow.id, message=f"Runbook '{runbook.name}' accepted"))
    session.add(
        RunbookExecution(
            runbook_id=runbook.id,
            workflow_id=workflow.id,
            input_values=run_inputs,
            input_digest=input_digest,
            plan_revision=runbook.plan_revision,
            connection_versions=connection_versions,
        )
    )
    await session.commit()
    await session.refresh(workflow)
    background_tasks.add_task(
        _execute_saved_plan,
        request,
        workflow.id,
        plan,
        run_inputs,
        preflight_headers,
    )
    return await build_workflow_read(session, workflow)
