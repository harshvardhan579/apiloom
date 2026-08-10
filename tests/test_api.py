import httpx
import respx
from asgi_lifespan import LifespanManager

from app.api.v1.workflows import WorkflowCreate
from app.core.config import Settings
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
            assert (await client.get("/readiness")).json() == {"status": "ready"}

            invalid = await client.post("/api/v1/workflows", json={"prompt": "   "})
            assert invalid.status_code == 422

            created = await client.post(
                "/api/v1/workflows",
                json={"user_prompt": "Check the mock service"},
            )
            assert created.status_code == 202
            workflow_id = created.json()["id"]
            assert created.json()["user_prompt"] == "Check the mock service"

            workflow = await client.get(f"/api/v1/workflows/{workflow_id}")
            assert workflow.status_code == 200
            assert workflow.json()["status"] == "COMPLETED"
            assert workflow.json()["steps"][0]["output_data"] == {"service": "ready"}

            logs = await client.get(f"/api/v1/workflows/{workflow_id}/logs")
            assert logs.status_code == 200
            messages = [entry["message"] for entry in logs.json()]
            assert messages[0] == "Workflow accepted"
            assert messages[-1] == "Workflow completed"

            missing = await client.get("/api/v1/workflows/00000000-0000-0000-0000-000000000000")
            assert missing.status_code == 404


async def test_malformed_llm_plan_marks_workflow_failed_without_crashing(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'malformed.sqlite3'}")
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
            assert created.status_code == 202
            workflow_id = created.json()["id"]

            workflow = await client.get(f"/api/v1/workflows/{workflow_id}")
            logs = await client.get(f"/api/v1/workflows/{workflow_id}/logs")

    assert workflow.status_code == 200
    assert workflow.json()["status"] == "FAILED"
    assert workflow.json()["steps"] == []
    assert logs.status_code == 200
    assert logs.json()[-1]["level"] == "ERROR"
    assert "planning failed" in logs.json()[-1]["message"].lower()
