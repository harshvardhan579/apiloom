from contextlib import asynccontextmanager
import logging
import secrets
import time
from collections import defaultdict, deque
from typing import AsyncIterator

import httpx
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import text

from app import __version__
from app.agent.executor import WorkflowExecutor
from app.agent.planner import LLMPlanner, StructuredModel
from app.api.v1.connections import router as connections_router
from app.api.v1.runbooks import router as runbooks_router
from app.api.v1.workflows import router as workflows_router
from app.core.config import Settings, get_settings
from app.core.database import Database
from app.core.outbound_policy import OutboundPolicy, PolicyAsyncHTTPTransport


logger = logging.getLogger("apiloom")
PUBLIC_PATHS = frozenset({"/healthz", "/readiness", "/docs", "/openapi.json"})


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
        if http_client is None:
            outbound_policy = OutboundPolicy(resolved_settings.private_origin_list)
        else:

            async def injected_client_resolver(_hostname: str, _port: int) -> tuple[str, ...]:
                # Tests and embedded callers inject the actual HTTP transport; retain
                # literal-IP/private-origin checks without performing unrelated DNS I/O.
                return ("93.184.216.34",)

            outbound_policy = OutboundPolicy(
                resolved_settings.private_origin_list,
                resolver=injected_client_resolver,
            )
        client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(resolved_settings.http_timeout_seconds),
            transport=PolicyAsyncHTTPTransport(outbound_policy),
            follow_redirects=False,
            trust_env=False,
        )
        app.state.settings = resolved_settings
        app.state.database = database
        app.state.planner = LLMPlanner(resolved_settings, model=planner_model)
        app.state.http_client = client
        app.state.outbound_policy = outbound_policy
        app.state.executor = WorkflowExecutor(
            resolved_settings,
            database.session_factory,
            client,
            outbound_policy if http_client is None else None,
        )
        if resolved_settings.auto_create_tables:
            await database.create_tables()
        if resolved_settings.api_token is None:
            logger.warning(
                "APILOOM_API_TOKEN is not configured; keep API and frontend host ports bound "
                "to loopback only"
            )
        if "*" in resolved_settings.allowed_host_list or "*" in resolved_settings.cors_origin_list:
            logger.warning("Unsafe wildcard host/origin configuration is enabled")
        try:
            from app.agent.executor import reconcile_stale_workflows

            await reconcile_stale_workflows(
                database.session_factory,
                resolved_settings.stale_workflow_seconds,
                resolved_settings.max_audit_message_length,
            )
        except ImportError:
            logger.warning("Startup workflow reconciliation is unavailable")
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
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=resolved_settings.allowed_host_list,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-APILoom-Token"],
    )

    rate_windows: defaultdict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def local_security_boundary(request: Request, call_next):
        if request.method == "OPTIONS":
            response = await call_next(request)
        else:
            configured_token = resolved_settings.api_token
            if configured_token is not None and request.url.path not in PUBLIC_PATHS:
                authorization = request.headers.get("authorization", "")
                supplied = (
                    authorization[7:]
                    if authorization.lower().startswith("bearer ")
                    else request.headers.get("x-apiloom-token", "")
                )
                if not supplied or not secrets.compare_digest(
                    supplied,
                    configured_token.get_secret_value(),
                ):
                    return JSONResponse(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        content={"detail": "API authentication required"},
                        headers={"WWW-Authenticate": "Bearer"},
                    )

            content_length = request.headers.get("content-length")
            if content_length:
                try:
                    if int(content_length) > resolved_settings.max_request_body_bytes:
                        return JSONResponse(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            content={"detail": "request body exceeds configured byte limit"},
                        )
                except ValueError:
                    return JSONResponse(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        content={"detail": "invalid Content-Length header"},
                    )

            rate_key = None
            rate_limit = None
            if request.method == "POST" and request.url.path == "/api/v1/runbooks/preview":
                rate_key = "preview"
                rate_limit = resolved_settings.preview_rate_limit_per_minute
            elif request.method == "POST" and request.url.path in {
                "/api/v1/workflows",
                "/api/v1/runbooks",
            }:
                rate_key = "create"
                rate_limit = resolved_settings.workflow_create_rate_limit_per_minute
            if rate_key and rate_limit:
                now = time.monotonic()
                window = rate_windows[rate_key]
                while window and window[0] <= now - 60:
                    window.popleft()
                if len(window) >= rate_limit:
                    return JSONResponse(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        content={"detail": "local rate limit exceeded"},
                        headers={"Retry-After": "60"},
                    )
                window.append(now)
            response = await call_next(request)

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src https://cdn.jsdelivr.net; "
            "script-src 'unsafe-inline' https://cdn.jsdelivr.net; "
            "img-src data: https://fastapi.tiangolo.com; "
            "connect-src 'self'; "
            "frame-ancestors 'none'"
            if request.url.path == "/docs"
            else "default-src 'none'; frame-ancestors 'none'"
        )
        return response

    app.include_router(connections_router)
    app.include_router(runbooks_router)
    app.include_router(workflows_router)

    @app.exception_handler(RequestValidationError)
    async def sanitized_validation_error(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        # Pydantic includes rejected input values in its default error details.
        # Connection payloads can contain secrets, so API validation responses
        # consistently omit echoed input while retaining locations/messages.
        errors = [
            {key: value for key, value in error.items() if key != "input"} for error in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=jsonable_encoder({"detail": errors}),
        )

    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readiness", tags=["health"])
    async def readiness(request: Request) -> dict[str, object]:
        try:
            async with request.app.state.database.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="database is not ready",
            ) from exc
        warnings: list[str] = []
        if resolved_settings.api_token is None:
            warnings.append("API token is not configured; loopback-only exposure is required")
        if resolved_settings.openai_api_key is None:
            warnings.append("OpenAI planning is unavailable until OPENAI_API_KEY is configured")
        if resolved_settings.connection_encryption_key is None:
            warnings.append(
                "Encrypted connections are unavailable until an encryption key is configured"
            )
        return {
            "status": "ready",
            "checks": {"database": "ready", "migrations": "managed"},
            "warnings": warnings,
        }

    return app


app = create_app()
