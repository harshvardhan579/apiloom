import os
from collections.abc import AsyncIterator

import httpx
import pytest

# Tests must not inherit local credentials or policy exceptions from a developer's
# .env file. Individual security tests pass explicit values when they need them.
os.environ["APILOOM_API_TOKEN"] = ""
os.environ["APILOOM_CONNECTION_ENCRYPTION_KEY"] = ""
os.environ["OPENAI_API_KEY"] = ""
os.environ["PRIVATE_ORIGIN_ALLOWLIST"] = ""

from app.core.config import Settings
from app.core.database import Database


@pytest.fixture
def test_settings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.sqlite3'}",
        openai_api_key=None,
        auto_create_tables=True,
        max_retry_attempts=3,
        retry_min_wait_seconds=0,
        retry_max_wait_seconds=0,
    )


@pytest.fixture
async def database(test_settings: Settings) -> AsyncIterator[Database]:
    database = Database(test_settings)
    await database.create_tables()
    yield database
    await database.dispose()


@pytest.fixture
async def external_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=2) as client:
        yield client
