from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, Column, DateTime, Enum as SAEnum, ForeignKey, UniqueConstraint
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class WorkflowStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLING = "CANCELLING"
    CANCELLED = "CANCELLED"
    INTERRUPTED = "INTERRUPTED"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"


class AuditLevel(str, Enum):
    INFO = "INFO"
    WARN = "WARN"
    ERROR = "ERROR"


class ConnectionAuthType(str, Enum):
    BEARER = "BEARER"
    API_KEY = "API_KEY"


class Workflow(SQLModel, table=True):
    __tablename__ = "workflows"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_prompt: str
    status: WorkflowStatus = Field(
        default=WorkflowStatus.PENDING,
        sa_column=Column(SAEnum(WorkflowStatus), nullable=False, index=True),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    last_heartbeat_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True, index=True),
    )
    cancellation_requested_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )


class Runbook(SQLModel, table=True):
    __tablename__ = "runbooks"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    name: str = Field(index=True)
    description: str = ""
    source_prompt: str
    plan_json: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    is_favorite: bool = Field(default=False, index=True)
    plan_revision: str = Field(default_factory=lambda: str(uuid4()), index=True)
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class RunbookExecution(SQLModel, table=True):
    __tablename__ = "runbook_executions"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    runbook_id: UUID = Field(
        sa_column=Column(ForeignKey("runbooks.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    workflow_id: UUID = Field(
        sa_column=Column(ForeignKey("workflows.id", ondelete="RESTRICT"), nullable=False, index=True)
    )
    input_values: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )
    input_digest: str = Field(default="")
    plan_revision: str = Field(default="")
    connection_versions: dict[str, int] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )


class Connection(SQLModel, table=True):
    __tablename__ = "connections"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    name: str = Field(index=True)
    allowed_origin: str = Field(index=True)
    auth_type: ConnectionAuthType = Field(
        sa_column=Column(SAEnum(ConnectionAuthType), nullable=False, index=True)
    )
    header_name: str | None = None
    encrypted_secret: str
    version: int = Field(default=1, ge=1)
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class RunbookConnectionBinding(SQLModel, table=True):
    __tablename__ = "runbook_connection_bindings"
    __table_args__ = (
        UniqueConstraint("runbook_id", "connection_id", name="uq_runbook_connection_binding"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    runbook_id: UUID = Field(
        sa_column=Column(ForeignKey("runbooks.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    connection_id: UUID = Field(
        sa_column=Column(ForeignKey("connections.id", ondelete="RESTRICT"), nullable=False, index=True)
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )


class ExecutionStep(SQLModel, table=True):
    __tablename__ = "execution_steps"
    __table_args__ = (
        UniqueConstraint("workflow_id", "step_order", name="uq_execution_step_order"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    workflow_id: UUID = Field(
        sa_column=Column(ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    step_order: int = Field(index=True, ge=1)
    method: str
    url: str
    headers: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    response_status: int | None = None
    output_data: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    attempt_count: int = Field(default=0, ge=0)
    outcome: str | None = Field(default=None, index=True)
    retry_policy: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )


class PlanPreviewGrant(SQLModel, table=True):
    """Short-lived server-side binding for an exact mutation review."""

    __tablename__ = "plan_preview_grants"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    runbook_id: UUID = Field(
        sa_column=Column(ForeignKey("runbooks.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    plan_revision: str = Field(index=True)
    input_digest: str
    connection_versions: dict[str, int] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    expires_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False, index=True))
    consumed_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )


class AssertionResult(SQLModel, table=True):
    __tablename__ = "assertion_results"
    __table_args__ = (
        UniqueConstraint("step_id", "assertion_order", name="uq_step_assertion_order"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    workflow_id: UUID = Field(
        sa_column=Column(ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    step_id: UUID = Field(
        sa_column=Column(
            ForeignKey("execution_steps.id", ondelete="CASCADE"), nullable=False, index=True
        )
    )
    assertion_order: int = Field(ge=1)
    path: str
    operator: str
    expected: Any = Field(default=None, sa_column=Column(JSON, nullable=True))
    actual: Any = Field(default=None, sa_column=Column(JSON, nullable=True))
    passed: bool = Field(index=True)
    message: str
    timestamp: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )


class WorkflowResult(SQLModel, table=True):
    __tablename__ = "workflow_results"

    workflow_id: UUID = Field(
        sa_column=Column(
            ForeignKey("workflows.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        )
    )
    output_data: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_logs"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    workflow_id: UUID = Field(
        sa_column=Column(ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    step_id: UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("execution_steps.id", ondelete="SET NULL"), nullable=True, index=True
        ),
    )
    level: AuditLevel = Field(
        default=AuditLevel.INFO,
        sa_column=Column(SAEnum(AuditLevel), nullable=False, index=True),
    )
    message: str
    timestamp: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
