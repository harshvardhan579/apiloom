from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, Column, DateTime, Enum as SAEnum, ForeignKey
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class WorkflowStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class AuditLevel(str, Enum):
    INFO = "INFO"
    WARN = "WARN"
    ERROR = "ERROR"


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


class ExecutionStep(SQLModel, table=True):
    __tablename__ = "execution_steps"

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
