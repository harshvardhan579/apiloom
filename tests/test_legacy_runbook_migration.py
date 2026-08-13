import asyncio
from copy import deepcopy
from uuid import uuid4

from alembic import command
from alembic.config import Config
import httpx
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select, text

from app.agent.planner import WorkflowPlan
from app.core.config import Settings, get_settings
from app.core.database import Database
from app.db.models import (
    AuditLog,
    Connection,
    ConnectionAuthType,
    ExecutionStep,
    Runbook,
    RunbookConnectionBinding,
    RunbookExecution,
    Workflow,
    WorkflowStatus,
)
from app.main import create_app


def _upgrade(database_url: str, revision: str) -> None:
    # migrations/env.py intentionally gets its URL from Settings rather than the
    # Alembic config, matching the production migration container.
    import os

    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    get_settings.cache_clear()
    try:
        command.upgrade(Config("alembic.ini"), revision)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
        get_settings.cache_clear()


async def test_legacy_input_types_migrate_without_losing_runbook_records(tmp_path):
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'legacy.sqlite3'}"
    await asyncio.to_thread(_upgrade, database_url, "0002_p0_hardening")
    database = Database(Settings(database_url=database_url))
    runbook_id = uuid4()
    workflow_id = uuid4()
    old_revision = "approved-before-input-types"
    legacy_inputs = [
        {"name": "enabled", "label": "Enabled", "default": True, "required": False},
        {"name": "attempts", "label": "Attempts", "default": 3, "required": False},
        {"name": "ratio", "label": "Ratio", "default": 1.5, "required": False},
        {"name": "account_id", "label": "Account ID", "required": True},
        {"name": "note", "label": "Note", "default": "hello", "required": False},
        {"name": "optional", "label": "Optional", "default": None, "required": False},
        {"name": "typed", "label": "Typed", "type": "string", "required": True},
    ]
    legacy_plan = {
        "inputs": deepcopy(legacy_inputs),
        "steps": [
            {
                "step_order": 1,
                "description": "Fetch a record",
                "method": "GET",
                "url": "https://example.com/records/{{input.account_id}}",
                "headers": {"X-Preserved": "yes"},
                "payload": {},
                "depends_on": [],
            }
        ],
        "output_mapping": {"record": "{{step.1.output}}"},
    }
    try:
        async with database.session_factory() as session:
            workflow = Workflow(id=workflow_id, user_prompt="legacy history", status=WorkflowStatus.COMPLETED)
            runbook = Runbook(
                id=runbook_id,
                name="Legacy runbook",
                description="must survive",
                source_prompt="fetch a record",
                plan_json=legacy_plan,
                plan_revision=old_revision,
            )
            connection = Connection(
                name="Legacy connection",
                allowed_origin="https://example.com",
                auth_type=ConnectionAuthType.BEARER,
                encrypted_secret="preserved-ciphertext",
            )
            session.add_all([workflow, runbook, connection])
            await session.flush()
            session.add_all(
                [
                    ExecutionStep(
                        workflow_id=workflow.id,
                        step_order=1,
                        method="GET",
                        url="https://example.com/records/abc",
                    ),
                    AuditLog(workflow_id=workflow.id, message="legacy audit history"),
                    RunbookConnectionBinding(
                        runbook_id=runbook.id,
                        connection_id=connection.id,
                    ),
                    RunbookExecution(
                        runbook_id=runbook.id,
                        workflow_id=workflow.id,
                        input_values={"account_id": "abc"},
                        plan_revision=old_revision,
                    ),
                ]
            )
            await session.commit()
    finally:
        await database.dispose()

    await asyncio.to_thread(_upgrade, database_url, "head")

    database = Database(Settings(database_url=database_url))
    try:
        async with database.session_factory() as session:
            revision = await session.scalar(text("SELECT version_num FROM alembic_version"))
            migrated = await session.get(Runbook, runbook_id)
            assert revision == "0003_legacy_runbook_input_types"
            assert migrated is not None
            assert migrated.plan_revision != old_revision
            assert migrated.plan_json["inputs"] == [
                {**legacy_inputs[0], "type": "boolean"},
                {**legacy_inputs[1], "type": "integer"},
                {**legacy_inputs[2], "type": "number"},
                {**legacy_inputs[3], "type": "string"},
                {**legacy_inputs[4], "type": "string"},
                {**legacy_inputs[5], "type": "string"},
                legacy_inputs[6],
            ]
            assert migrated.plan_json["steps"] == legacy_plan["steps"]
            assert migrated.plan_json["output_mapping"] == legacy_plan["output_mapping"]
            WorkflowPlan.model_validate(migrated.plan_json)

            for model in (
                Workflow,
                ExecutionStep,
                AuditLog,
                RunbookConnectionBinding,
                RunbookExecution,
            ):
                assert await session.scalar(select(func.count()).select_from(model)) == 1
    finally:
        await database.dispose()

    app = create_app(
        Settings(database_url=database_url, auto_create_tables=False),
        http_client=httpx.AsyncClient(timeout=2),
    )
    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/runbooks")
    assert response.status_code == 200
    assert response.json()[0]["id"] == str(runbook_id)
    assert response.json()[0]["plan"]["inputs"][0]["type"] == "boolean"
    assert response.json()[0]["needs_repair"] is False
