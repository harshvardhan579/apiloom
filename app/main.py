from contextlib import asynccontextmanager
from typing import AsyncIterator

import httpx
from fastapi import FastAPI, HTTPException, Request, status
from sqlalchemy import text

from app import __version__
from app.agent.executor import WorkflowExecutor
from app.agent.planner import LLMPlanner, StructuredModel
from app.api.v1.workflows import router as workflows_router
from app.core.config import Settings, get_settings
from app.core.database import Database


def create_app(
    settings: Settings | None = None,
    *,
    planner_model: StructuredModel | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database(resolved_settings)
        client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(resolved_settings.http_timeout_seconds)
        )
        app.state.settings = resolved_settings
        app.state.database = database
        app.state.planner = LLMPlanner(resolved_settings, model=planner_model)
        app.state.http_client = client
        app.state.executor = WorkflowExecutor(
            resolved_settings,
            database.session_factory,
            client,
        )
        if resolved_settings.auto_create_tables:
            await database.create_tables()
        try:
            yield
        finally:
            await client.aclose()
            await database.dispose()

    app = FastAPI(
        title=resolved_settings.app_name,
        version=__version__,
        lifespan=lifespan,
    )
    app.include_router(workflows_router)

    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readiness", tags=["health"])
    async def readiness(request: Request) -> dict[str, str]:
        try:
            async with request.app.state.database.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="database is not ready",
            ) from exc
        return {"status": "ready"}

    return app


app = create_app()
