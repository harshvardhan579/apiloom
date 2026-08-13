from datetime import timedelta

import httpx
from asgi_lifespan import LifespanManager

from app.core.config import Settings
from app.db.models import Workflow, WorkflowStatus, utc_now
from app.main import create_app


async def _client(app, *, base_url: str = "http://test"):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base_url)


def test_blank_optional_secrets_are_treated_as_unset():
    settings = Settings(
        APILOOM_API_TOKEN="  ",
        APILOOM_CONNECTION_ENCRYPTION_KEY="",
        openai_api_key="",
    )
    assert settings.api_token is None
    assert settings.connection_encryption_key is None
    assert settings.openai_api_key is None


async def test_optional_api_token_host_cors_and_security_headers(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'boundary.sqlite3'}",
        auto_create_tables=True,
        APILOOM_API_TOKEN="local-test-token",
    )
    app = create_app(settings, http_client=httpx.AsyncClient())
    async with LifespanManager(app):
        async with await _client(app) as client:
            health = await client.get("/healthz")
            readiness = await client.get("/readiness")
            assert health.status_code == readiness.status_code == 200
            assert "api_token" not in readiness.text.lower()
            assert "local-test-token" not in readiness.text

            docs = await client.get("/docs")
            schema = await client.get("/openapi.json")
            assert docs.status_code == schema.status_code == 200
            assert schema.json()["info"]["version"] == "0.1.0-alpha"
            docs_csp = docs.headers["content-security-policy"]
            assert "script-src 'unsafe-inline' https://cdn.jsdelivr.net" in docs_csp
            assert "style-src https://cdn.jsdelivr.net" in docs_csp
            assert "connect-src 'self'" in docs_csp
            assert "frame-ancestors 'none'" in docs_csp

            missing = await client.get("/api/v1/workflows")
            invalid = await client.get(
                "/api/v1/workflows", headers={"Authorization": "Bearer wrong"}
            )
            valid = await client.get(
                "/api/v1/workflows",
                headers={"Authorization": "Bearer local-test-token"},
            )
            assert missing.status_code == invalid.status_code == 401
            assert valid.status_code == 200
            assert valid.headers["x-content-type-options"] == "nosniff"
            assert valid.headers["x-frame-options"] == "DENY"
            assert "frame-ancestors 'none'" in valid.headers["content-security-policy"]
            assert "strict-transport-security" not in valid.headers

            rejected_cors = await client.options(
                "/api/v1/workflows",
                headers={
                    "Origin": "https://attacker.example",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert rejected_cors.status_code == 400
            assert "access-control-allow-origin" not in rejected_cors.headers

        async with await _client(app, base_url="http://evil.example") as invalid_host:
            assert (await invalid_host.get("/healthz")).status_code == 400


async def test_request_body_limit_and_legacy_execution_bypass_are_enforced(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'limits.sqlite3'}",
        auto_create_tables=True,
        max_request_body_bytes=1024,
    )
    app = create_app(settings, http_client=httpx.AsyncClient())
    async with LifespanManager(app):
        async with await _client(app) as client:
            oversized = await client.post(
                "/api/v1/runbooks/preview",
                content=b"x" * 1025,
                headers={"Content-Type": "application/json"},
            )
            assert oversized.status_code == 413
            legacy = await client.post(
                "/api/v1/workflows", json={"prompt": "POST to an arbitrary destination"}
            )
            assert legacy.status_code == 410
            assert (await client.get("/api/v1/workflows")).json() == []


async def test_workflow_deletion_and_retention_purge(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'purge.sqlite3'}",
        auto_create_tables=True,
    )
    app = create_app(settings, http_client=httpx.AsyncClient())
    async with LifespanManager(app):
        async with app.state.database.session_factory() as session:
            old = Workflow(
                user_prompt="old history",
                status=WorkflowStatus.COMPLETED,
                created_at=utc_now() - timedelta(days=40),
                updated_at=utc_now() - timedelta(days=40),
            )
            recent = Workflow(user_prompt="recent", status=WorkflowStatus.FAILED)
            active = Workflow(user_prompt="active", status=WorkflowStatus.RUNNING)
            session.add_all([old, recent, active])
            await session.commit()
            old_id, recent_id, active_id = old.id, recent.id, active.id

        async with await _client(app) as client:
            purge = await client.post("/api/v1/workflows/purge", json={"older_than_days": 30})
            assert purge.json() == {"deleted_workflows": 1}
            assert (await client.get(f"/api/v1/workflows/{old_id}")).status_code == 404
            assert (await client.delete(f"/api/v1/workflows/{active_id}")).status_code == 409
            assert (await client.delete(f"/api/v1/workflows/{recent_id}")).status_code == 204
