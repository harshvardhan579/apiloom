import httpx
from asgi_lifespan import LifespanManager
from cryptography.fernet import Fernet
from sqlmodel import select

from app.core.config import Settings
from app.db.models import Connection
from app.main import create_app


TEST_SECRET = "intentional-connection-api-test-secret"


def _settings(tmp_path, filename: str, *, encryption: bool = True) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / filename}",
        auto_create_tables=True,
        APILOOM_CONNECTION_ENCRYPTION_KEY=(
            Fernet.generate_key().decode("ascii") if encryption else None
        ),
    )


async def _client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    )


async def test_connection_crud_encrypts_and_never_returns_secret_material(tmp_path):
    app = create_app(
        _settings(tmp_path, "connections.sqlite3"),
        http_client=httpx.AsyncClient(timeout=2),
    )
    async with LifespanManager(app):
        async with await _client(app) as client:
            created = await client.post(
                "/api/v1/connections",
                json={
                    "name": "Example API",
                    "allowed_origin": "https://EXAMPLE.com:443/",
                    "auth_type": "API_KEY",
                    "header_name": "X-Example-Key",
                    "secret": TEST_SECRET,
                },
            )
            assert created.status_code == 201
            metadata = created.json()
            assert metadata["allowed_origin"] == "https://example.com"
            assert set(metadata) == {
                "id",
                "name",
                "allowed_origin",
                "auth_type",
                "header_name",
                "created_at",
                "updated_at",
            }
            assert TEST_SECRET not in created.text

            listed = await client.get("/api/v1/connections")
            assert listed.status_code == 200
            assert listed.json() == [metadata]
            assert TEST_SECRET not in listed.text

            rotated = await client.patch(
                f"/api/v1/connections/{metadata['id']}",
                json={"name": "Renamed API", "secret": "replacement-test-secret"},
            )
            assert rotated.status_code == 200
            assert rotated.json()["name"] == "Renamed API"
            assert "replacement-test-secret" not in rotated.text

            async with app.state.database.session_factory() as session:
                stored = (await session.execute(select(Connection))).scalar_one()
                assert stored.encrypted_secret not in {TEST_SECRET, "replacement-test-secret"}
                assert "replacement-test-secret" not in stored.encrypted_secret

            deleted = await client.delete(f"/api/v1/connections/{metadata['id']}")
            assert deleted.status_code == 204
            assert (await client.get("/api/v1/connections")).json() == []


async def test_missing_key_and_invalid_connection_values_are_safe(tmp_path):
    app = create_app(
        _settings(tmp_path, "missing-key.sqlite3", encryption=False),
        http_client=httpx.AsyncClient(timeout=2),
    )
    async with LifespanManager(app):
        async with await _client(app) as client:
            missing_key = await client.post(
                "/api/v1/connections",
                json={
                    "name": "No key",
                    "allowed_origin": "https://example.com",
                    "auth_type": "BEARER",
                    "secret": TEST_SECRET,
                },
            )
            assert missing_key.status_code == 503
            assert "APILOOM_CONNECTION_ENCRYPTION_KEY" in missing_key.json()["detail"]
            assert TEST_SECRET not in missing_key.text

            unsafe_origins = [
                "http://example.com",
                "https://127.0.0.2",
                "https://169.254.169.254",
                "https://user:pass@example.com",
                "https://*.example.com",
                "https://example.com/path",
                "https://example.com?query=1",
            ]
            for origin in unsafe_origins:
                rejected = await client.post(
                    "/api/v1/connections",
                    json={
                        "name": "Unsafe",
                        "allowed_origin": origin,
                        "auth_type": "BEARER",
                        "secret": TEST_SECRET,
                    },
                )
                assert rejected.status_code == 422, origin
                assert TEST_SECRET not in rejected.text

            invalid_header = await client.post(
                "/api/v1/connections",
                json={
                    "name": "Bad header",
                    "allowed_origin": "https://example.com",
                    "auth_type": "API_KEY",
                    "header_name": "Bad Header: injected",
                    "secret": TEST_SECRET,
                },
            )
            assert invalid_header.status_code == 422
            assert TEST_SECRET not in invalid_header.text


async def test_bound_connection_cannot_be_deleted_until_unbound(tmp_path):
    app = create_app(
        _settings(tmp_path, "binding.sqlite3"),
        http_client=httpx.AsyncClient(timeout=2),
    )
    async with LifespanManager(app):
        async with await _client(app) as client:
            connection = await client.post(
                "/api/v1/connections",
                json={
                    "name": "Bound API",
                    "allowed_origin": "https://example.com",
                    "auth_type": "BEARER",
                    "secret": TEST_SECRET,
                },
            )
            connection_id = connection.json()["id"]
            runbook = await client.post(
                "/api/v1/runbooks",
                json={
                    "name": "Bound runbook",
                    "source_prompt": "Fetch a record",
                    "plan": {
                        "steps": [
                            {
                                "step_order": 1,
                                "description": "Fetch record",
                                "method": "GET",
                                "url": "https://example.com/records/1",
                            }
                        ]
                    },
                    "connection_ids": [connection_id],
                },
            )
            assert runbook.status_code == 201
            assert runbook.json()["connections"][0]["id"] == connection_id

            blocked = await client.delete(f"/api/v1/connections/{connection_id}")
            assert blocked.status_code == 409
            assert "unbind" in blocked.json()["detail"].lower()

            unbound = await client.patch(
                f"/api/v1/runbooks/{runbook.json()['id']}",
                json={"connection_ids": []},
            )
            assert unbound.status_code == 200
            assert unbound.json()["connections"] == []
            assert (await client.delete(f"/api/v1/connections/{connection_id}")).status_code == 204
