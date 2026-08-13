import os
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.config import Settings
from app.core.database import Database
from app.db.models import AuditLog, Workflow


pytestmark = pytest.mark.postgres


@pytest.mark.skipif(not os.environ.get("APILOOM_TEST_POSTGRES_URL"), reason="PostgreSQL test URL not configured")
async def test_real_postgres_migrations_foreign_keys_and_cascade():
    database = Database(Settings(database_url=os.environ["APILOOM_TEST_POSTGRES_URL"]))
    try:
        async with database.engine.connect() as connection:
            revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
            assert revision == "0003_legacy_runbook_input_types"
        async with database.session_factory() as session:
            workflow = Workflow(id=uuid4(), user_prompt="postgres cascade")
            session.add(workflow)
            await session.flush()
            session.add(AuditLog(workflow_id=workflow.id, message="child"))
            await session.commit()
            await session.delete(workflow)
            await session.commit()
            remaining = await session.scalar(
                text("SELECT count(*) FROM audit_logs WHERE workflow_id = :id"),
                {"id": workflow.id},
            )
            assert remaining == 0
    finally:
        await database.dispose()
