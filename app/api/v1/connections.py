from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.agent.planner import WorkflowPlan
from app.api.v1.workflows import get_session
from app.core.crypto import (
    ConnectionEncryptionError,
    encrypt_secret,
    normalize_allowed_origin,
    request_origin,
    validate_header_name,
)
from app.db.models import (
    Connection,
    ConnectionAuthType,
    Runbook,
    RunbookConnectionBinding,
    utc_now,
)


router = APIRouter(prefix="/api/v1/connections", tags=["connections"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


class ConnectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    allowed_origin: str = Field(min_length=1, max_length=2_048)
    auth_type: ConnectionAuthType
    header_name: str | None = Field(default=None, max_length=200)
    secret: str = Field(min_length=1, max_length=20_000)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must contain non-whitespace text")
        return value

    @field_validator("allowed_origin")
    @classmethod
    def normalize_origin(cls, value: str) -> str:
        return normalize_allowed_origin(value)

    @model_validator(mode="after")
    def validate_auth_header(self) -> "ConnectionCreate":
        if self.auth_type == ConnectionAuthType.API_KEY:
            if self.header_name is None or not self.header_name.strip():
                raise ValueError("header_name is required for API-key connections")
            self.header_name = validate_header_name(self.header_name.strip())
        elif self.header_name is not None:
            raise ValueError("header_name must be null for bearer connections")
        return self


class ConnectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    allowed_origin: str | None = Field(default=None, min_length=1, max_length=2_048)
    header_name: str | None = Field(default=None, max_length=200)
    secret: str | None = Field(default=None, min_length=1, max_length=20_000)

    @field_validator("name")
    @classmethod
    def trim_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("name must contain non-whitespace text")
        return value

    @field_validator("allowed_origin")
    @classmethod
    def normalize_optional_origin(cls, value: str | None) -> str | None:
        return normalize_allowed_origin(value) if value is not None else None

    @field_validator("header_name")
    @classmethod
    def validate_optional_header(cls, value: str | None) -> str | None:
        return validate_header_name(value.strip()) if value is not None else None

    @model_validator(mode="after")
    def require_supported_non_null_field(self) -> "ConnectionUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one connection field is required")
        if any(getattr(self, field_name) is None for field_name in self.model_fields_set):
            raise ValueError("connection fields may not be null")
        return self


class ConnectionRead(BaseModel):
    id: UUID
    name: str
    allowed_origin: str
    auth_type: ConnectionAuthType
    header_name: str | None
    created_at: datetime
    updated_at: datetime


def _encryption_unavailable(exc: ConnectionEncryptionError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=(
            "Connection encryption is unavailable. Configure a valid "
            "APILOOM_CONNECTION_ENCRYPTION_KEY and restart APILoom."
        ),
    )


async def _validate_bound_origin_change(
    session: AsyncSession,
    connection: Connection,
    allowed_origin: str,
) -> None:
    result = await session.execute(
        select(Runbook, RunbookConnectionBinding)
        .join(
            RunbookConnectionBinding,
            RunbookConnectionBinding.runbook_id == Runbook.id,
        )
        .where(RunbookConnectionBinding.connection_id == connection.id)
    )
    for runbook, _binding in result.all():
        try:
            plan = WorkflowPlan.model_validate(runbook.plan_json)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Connection is bound to runbook '{runbook.name}', whose stored plan "
                    "needs repair before its origin binding can change"
                ),
            ) from exc
        plan_origins = {request_origin(step.url) for step in plan.steps}
        if allowed_origin not in plan_origins:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Connection is bound to runbook '{runbook.name}', whose plan does not "
                    "use the requested origin"
                ),
            )
        other_origins_result = await session.execute(
            select(Connection.allowed_origin)
            .join(
                RunbookConnectionBinding,
                RunbookConnectionBinding.connection_id == Connection.id,
            )
            .where(
                RunbookConnectionBinding.runbook_id == runbook.id,
                Connection.id != connection.id,
            )
        )
        if allowed_origin in set(other_origins_result.scalars().all()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Runbook '{runbook.name}' already has a connection for this origin",
            )


@router.post("", response_model=ConnectionRead, status_code=status.HTTP_201_CREATED)
async def create_connection(
    body: ConnectionCreate,
    request: Request,
    session: SessionDependency,
) -> ConnectionRead:
    try:
        encrypted_secret = encrypt_secret(
            body.secret,
            request.app.state.settings.connection_encryption_key,
        )
    except ConnectionEncryptionError as exc:
        raise _encryption_unavailable(exc) from exc
    connection = Connection(
        name=body.name,
        allowed_origin=body.allowed_origin,
        auth_type=body.auth_type,
        header_name=body.header_name,
        encrypted_secret=encrypted_secret,
    )
    session.add(connection)
    await session.commit()
    await session.refresh(connection)
    return ConnectionRead.model_validate(connection, from_attributes=True)


@router.get("", response_model=list[ConnectionRead])
async def list_connections(session: SessionDependency) -> list[ConnectionRead]:
    result = await session.execute(select(Connection).order_by(Connection.name, Connection.id))
    return [
        ConnectionRead.model_validate(connection, from_attributes=True)
        for connection in result.scalars().all()
    ]


@router.patch("/{connection_id}", response_model=ConnectionRead)
async def update_connection(
    connection_id: UUID,
    body: ConnectionUpdate,
    request: Request,
    session: SessionDependency,
) -> ConnectionRead:
    connection = await session.get(Connection, connection_id)
    if connection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found")
    if (
        "header_name" in body.model_fields_set
        and connection.auth_type != ConnectionAuthType.API_KEY
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="header_name is only supported for API-key connections",
        )
    if body.allowed_origin is not None and body.allowed_origin != connection.allowed_origin:
        await _validate_bound_origin_change(session, connection, body.allowed_origin)
    if body.secret is not None:
        try:
            connection.encrypted_secret = encrypt_secret(
                body.secret,
                request.app.state.settings.connection_encryption_key,
            )
        except ConnectionEncryptionError as exc:
            raise _encryption_unavailable(exc) from exc
    for field_name in ("name", "allowed_origin", "header_name"):
        if field_name in body.model_fields_set:
            setattr(connection, field_name, getattr(body, field_name))
    connection.updated_at = utc_now()
    connection.version += 1
    session.add(connection)
    await session.commit()
    await session.refresh(connection)
    return ConnectionRead.model_validate(connection, from_attributes=True)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(connection_id: UUID, session: SessionDependency) -> Response:
    connection = await session.get(Connection, connection_id)
    if connection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found")
    binding_count = await session.scalar(
        select(func.count(RunbookConnectionBinding.id)).where(
            RunbookConnectionBinding.connection_id == connection_id
        )
    )
    if binding_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Connection is still bound to a runbook; unbind it before deleting",
        )
    await session.delete(connection)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
