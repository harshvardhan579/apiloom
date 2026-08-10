#!/usr/bin/env python3
"""Offline end-to-end proof for APILoom using a real ASGI app and mocked REST APIs."""

import asyncio
import sys
import tempfile
from pathlib import Path

import httpx
import respx
from asgi_lifespan import LifespanManager

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


PROMPT = "Create a user on Mock API step 1, then fetch that user's profile in step 2"


class DemoStructuredModel:
    """Deterministic structured model used only by this offline verification script."""

    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        return self

    async def ainvoke(self, messages):
        return self.schema.model_validate(
            {
                "steps": [
                    {
                        "step_order": 1,
                        "description": "Create a user on Mock API",
                        "method": "POST",
                        "url": "https://mock.api/users",
                        "headers": {"Content-Type": "application/json"},
                        "payload": {"name": "Ada Lovelace"},
                    },
                    {
                        "step_order": 2,
                        "description": "Fetch the newly created user's profile",
                        "method": "GET",
                        "url": "https://mock.api/users/{{step_1.output.user_id}}",
                        "depends_on": [1],
                    },
                ]
            }
        )


async def run_demo() -> None:
    with tempfile.TemporaryDirectory(prefix="apiloom-demo-") as temporary_directory:
        db_path = Path(temporary_directory) / "demo.sqlite3"
        settings = Settings(
            environment="demo",
            database_url=f"sqlite+aiosqlite:///{db_path}",
            max_retry_attempts=3,
            retry_min_wait_seconds=0.01,
            retry_max_wait_seconds=0.02,
        )
        external_client = httpx.AsyncClient(timeout=2)
        app = create_app(
            settings,
            planner_model=DemoStructuredModel(),
            http_client=external_client,
        )

        with respx.mock(assert_all_called=True) as mock:
            create_user = mock.post("https://mock.api/users").mock(
                side_effect=[
                    httpx.Response(503, json={"error": "temporary outage"}),
                    httpx.Response(201, json={"user_id": "usr_123", "created": True}),
                ]
            )
            fetch_profile = mock.get("https://mock.api/users/usr_123").mock(
                return_value=httpx.Response(
                    200,
                    json={"user_id": "usr_123", "name": "Ada Lovelace", "active": True},
                )
            )

            async with LifespanManager(app):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app),
                    base_url="http://apiloom.local",
                ) as api:
                    response = await api.post("/api/v1/workflows", json={"prompt": PROMPT})
                    response.raise_for_status()
                    workflow_id = response.json()["id"]
                    print(f"Started workflow {workflow_id}")

                    for _ in range(100):
                        workflow_response = await api.get(f"/api/v1/workflows/{workflow_id}")
                        workflow_response.raise_for_status()
                        workflow = workflow_response.json()
                        if workflow["status"] in {"COMPLETED", "FAILED"}:
                            break
                        await asyncio.sleep(0.02)
                    else:
                        raise AssertionError("workflow did not reach a terminal state")

                    logs_response = await api.get(f"/api/v1/workflows/{workflow_id}/logs")
                    logs_response.raise_for_status()
                    logs = logs_response.json()

            print("\nAudit timeline")
            for entry in logs:
                print(f"{entry['timestamp']}  {entry['level']:<5}  {entry['message']}")

            assert workflow["status"] == "COMPLETED", workflow
            assert create_user.call_count == 2, "503 response was not retried exactly once"
            assert fetch_profile.called, "interpolated profile URL was not requested"
            assert workflow["steps"][1]["url"].endswith("/usr_123")
            assert workflow["steps"][1]["output_data"]["active"] is True
            assert any(entry["level"] == "WARN" and "retry" in entry["message"] for entry in logs)
            print("\nPASS: variable interpolation, retry recovery, persistence, and audit logging verified.")


if __name__ == "__main__":
    asyncio.run(run_demo())
