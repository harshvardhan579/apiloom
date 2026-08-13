import json

import httpx
import respx
from asgi_lifespan import LifespanManager

from app.agent.planner import WorkflowPlan
from app.api.v1.workflows import WorkflowCreate
from app.core.config import Settings
from app.db.models import Workflow
from app.main import create_app


class APIPlannerModel:
    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        return self

    async def ainvoke(self, messages):
        return self.schema.model_validate(
            {
                "steps": [
                    {
                        "step_order": 1,
                        "description": "Get status",
                        "method": "GET",
                        "url": "https://mock.api/status",
                    }
                ]
            }
        )


class MalformedPlannerModel:
    def with_structured_output(self, schema, **kwargs):
        return self

    async def ainvoke(self, messages):
        return {
            "steps": [
                {
                    "step_order": 2,
                    "description": "Invalid first step order",
                    "method": "GET",
                    "url": "https://mock.api/never-called",
                }
            ]
        }


def test_workflow_create_accepts_and_normalizes_both_prompt_names():
    assert WorkflowCreate.model_validate({"prompt": "  primary  "}).prompt == "primary"
    assert WorkflowCreate.model_validate({"user_prompt": "  alias  "}).prompt == "alias"


@respx.mock
async def test_workflow_api_and_health_probes(tmp_path):
    respx.get("https://mock.api/status").mock(
        return_value=httpx.Response(200, json={"service": "ready"})
    )
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'api.sqlite3'}",
        auto_create_tables=True,
        retry_min_wait_seconds=0,
        retry_max_wait_seconds=0,
    )
    external_client = httpx.AsyncClient(timeout=2)
    app = create_app(settings, planner_model=APIPlannerModel(), http_client=external_client)

    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            assert (await client.get("/healthz")).json() == {"status": "ok"}
            readiness = (await client.get("/readiness")).json()
            assert readiness["status"] == "ready"
            assert readiness["checks"] == {"database": "ready", "migrations": "managed"}

            invalid = await client.post("/api/v1/workflows", json={"prompt": "   "})
            assert invalid.status_code == 422

            created = await client.post(
                "/api/v1/workflows",
                json={"user_prompt": "Check the mock service"},
            )
            assert created.status_code == 410
            assert "Direct prompt execution is disabled" in created.json()["detail"]

            history = await client.get("/api/v1/workflows")
            assert history.status_code == 200
            assert history.json() == []

            missing = await client.get("/api/v1/workflows/00000000-0000-0000-0000-000000000000")
            assert missing.status_code == 404

            cors = await client.options(
                "/api/v1/workflows",
                headers={
                    "Origin": "http://localhost:3000",
                    "Access-Control-Request-Method": "POST",
                },
            )
            assert cors.status_code == 200
            assert cors.headers["access-control-allow-origin"] == "http://localhost:3000"


async def test_legacy_workflow_endpoint_never_invokes_even_a_malformed_planner(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'malformed.sqlite3'}",
        auto_create_tables=True,
    )
    app = create_app(
        settings,
        planner_model=MalformedPlannerModel(),
        http_client=httpx.AsyncClient(timeout=2),
    )

    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            created = await client.post(
                "/api/v1/workflows",
                json={"prompt": "Produce a malformed plan"},
            )
            assert created.status_code == 410
            assert (await client.get("/api/v1/workflows")).json() == []


async def test_malformed_encoded_upstream_is_sanitized_in_workflow_api(tmp_path):
    sensitive_body = "private-upstream-payload-that-must-not-be-exposed"
    attempts = 0

    async def malformed_transport(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            200,
            headers={"Content-Type": "application/json", "Content-Encoding": "gzip"},
            content=sensitive_body.encode("utf-8"),
        )

    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'encoded-error.sqlite3'}",
        auto_create_tables=True,
        max_retry_attempts=4,
        retry_min_wait_seconds=0,
        retry_max_wait_seconds=0,
    )
    external_client = httpx.AsyncClient(transport=httpx.MockTransport(malformed_transport))
    app = create_app(settings, planner_model=APIPlannerModel(), http_client=external_client)
    plan = WorkflowPlan.model_validate(
        {
            "steps": [
                {
                    "step_order": 1,
                    "description": "Fetch malformed encoded JSON",
                    "method": "GET",
                    "url": "https://mock.api/malformed-encoding",
                }
            ]
        }
    )

    async with LifespanManager(app):
        async with app.state.database.session_factory() as session:
            workflow = Workflow(user_prompt="malformed encoded upstream")
            session.add(workflow)
            await session.commit()
            workflow_id = workflow.id

        await app.state.executor.execute(workflow_id, plan)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            workflow_response = await client.get(f"/api/v1/workflows/{workflow_id}")
            logs_response = await client.get(f"/api/v1/workflows/{workflow_id}/logs")

    assert attempts == 4
    assert workflow_response.status_code == 200
    assert logs_response.status_code == 200
    workflow_data = workflow_response.json()
    assert workflow_data["status"] == "FAILED"
    assert workflow_data["steps"][0]["attempt_count"] == 4
    assert workflow_data["steps"][0]["output_data"] == {"error": "request failed"}
    exposed_api_data = json.dumps(
        {"workflow": workflow_data, "logs": logs_response.json()},
        separators=(",", ":"),
    )
    assert sensitive_body not in exposed_api_data
    assert "Traceback" not in exposed_api_data
