import httpx
import respx
from asgi_lifespan import LifespanManager
from cryptography.fernet import Fernet
from sqlmodel import select

from app.core.config import Settings
from app.db.models import Runbook, RunbookExecution
from app.main import create_app


READ_PLAN = {
    "inputs": [
        {
            "name": "post_id",
            "label": "Post ID",
            "description": "The post to fetch",
            "type": "integer",
            "required": True,
        }
    ],
    "steps": [
        {
            "step_order": 1,
            "description": "Fetch post",
            "method": "GET",
            "url": "https://jsonplaceholder.typicode.com/posts/{{input.post_id}}",
        }
    ],
}

MUTATING_PLAN = {
    "inputs": [],
    "steps": [
        {
            "step_order": 1,
            "description": "Create post",
            "method": "POST",
            "url": "https://jsonplaceholder.typicode.com/posts",
            "payload": {"title": "A reusable runbook"},
        }
    ],
}


class CountingPlannerModel:
    def __init__(self, plan=None):
        self.plan = plan or READ_PLAN
        self.call_count = 0
        self.schema = None

    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        return self

    async def ainvoke(self, messages):
        self.call_count += 1
        return self.schema.model_validate(self.plan)


def _settings(tmp_path, filename: str) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / filename}",
        auto_create_tables=True,
        openai_api_key=None,
        retry_min_wait_seconds=0,
        retry_max_wait_seconds=0,
    )


def _create_body(plan=READ_PLAN):
    return {
        "name": "Post lookup",
        "description": "Fetch one JSONPlaceholder post",
        "source_prompt": "Fetch a post by reusable ID",
        "plan": plan,
        "is_favorite": False,
    }


async def test_preview_calls_planner_once_without_persisting_or_executing(tmp_path):
    planner = CountingPlannerModel()
    external_client = httpx.AsyncClient(timeout=2)
    app = create_app(
        _settings(tmp_path, "preview.sqlite3"),
        planner_model=planner,
        http_client=external_client,
    )

    with respx.mock(assert_all_called=False) as router:
        async with LifespanManager(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.post(
                    "/api/v1/runbooks/preview",
                    json={"prompt": "  Fetch a post with a reusable ID  "},
                )
                workflows = await client.get("/api/v1/workflows")
                runbooks = await client.get("/api/v1/runbooks")

    assert response.status_code == 200
    assert response.json()["source_prompt"] == "Fetch a post with a reusable ID"
    assert response.json()["risk"] == {
        "requires_confirmation": False,
        "methods": ["GET"],
        "domains": ["jsonplaceholder.typicode.com"],
        "mutating_steps": [],
    }
    assert response.json()["plan"]["inputs"][0]["name"] == "post_id"
    assert planner.call_count == 1
    assert workflows.json() == []
    assert runbooks.json() == []
    assert len(router.calls) == 0


async def test_saving_rejects_secret_input_definitions(tmp_path):
    app = create_app(
        _settings(tmp_path, "secrets.sqlite3"),
        planner_model=CountingPlannerModel(),
        http_client=httpx.AsyncClient(timeout=2),
    )
    unsafe = _create_body(
        {
            "inputs": [{"name": "api_key", "label": "API key", "type": "string"}],
            "steps": [
                {
                    "step_order": 1,
                    "description": "Unsafe header",
                    "method": "GET",
                    "url": "https://example.com/data",
                    "headers": {"Authorization": "{{input.api_key}}"},
                }
            ],
        }
    )

    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            rejected = await client.post("/api/v1/runbooks", json=unsafe)
            assert rejected.status_code == 422
            assert "cannot represent" in str(rejected.json()).lower()
            assert (await client.get("/api/v1/runbooks")).json() == []


async def test_malformed_persisted_runbook_is_reported_without_hiding_valid_runbooks(tmp_path):
    app = create_app(
        _settings(tmp_path, "malformed-persisted.sqlite3"),
        planner_model=CountingPlannerModel(),
        http_client=httpx.AsyncClient(timeout=2),
    )

    async with LifespanManager(app):
        async with app.state.database.session_factory() as session:
            broken = Runbook(
                name="Needs repair",
                source_prompt="legacy malformed plan",
                plan_json={"inputs": "not-a-list", "steps": []},
            )
            session.add(broken)
            await session.commit()
            broken_id = broken.id

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            valid = await client.post("/api/v1/runbooks", json=_create_body())
            listed = await client.get("/api/v1/runbooks")
            broken_read = await client.get(f"/api/v1/runbooks/{broken_id}")
            broken_preview = await client.post(
                f"/api/v1/runbooks/{broken_id}/preview", json={"inputs": {}}
            )

    assert valid.status_code == 201
    assert listed.status_code == 200
    by_name = {item["name"]: item for item in listed.json()}
    assert set(by_name) == {"Needs repair", "Post lookup"}
    assert by_name["Post lookup"]["needs_repair"] is False
    assert by_name["Needs repair"]["plan"] is None
    assert by_name["Needs repair"]["needs_repair"] is True
    assert "failed validation" in by_name["Needs repair"]["repair_diagnostic"]
    assert broken_read.status_code == 200
    assert broken_read.json()["needs_repair"] is True
    assert broken_preview.status_code == 409
    assert "failed validation" in broken_preview.json()["detail"]


async def test_new_runbook_input_type_remains_required_at_the_api_boundary(tmp_path):
    app = create_app(
        _settings(tmp_path, "required-input-type.sqlite3"),
        http_client=httpx.AsyncClient(timeout=2),
    )
    legacy_shape = _create_body(
        {
            "inputs": [{"name": "account_id", "label": "Account ID", "required": True}],
            "steps": [
                {
                    "step_order": 1,
                    "description": "Fetch account",
                    "method": "GET",
                    "url": "https://example.com/accounts/{{input.account_id}}",
                }
            ],
        }
    )

    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post("/api/v1/runbooks", json=legacy_shape)

    assert response.status_code == 422
    assert any(error["loc"][-1] == "type" for error in response.json()["detail"])


@respx.mock
async def test_saved_runbook_crud_and_two_direct_executions_bypass_planner(tmp_path):
    post_one = respx.get("https://jsonplaceholder.typicode.com/posts/1").mock(
        return_value=httpx.Response(200, json={"id": 1, "title": "one"})
    )
    post_two = respx.get("https://jsonplaceholder.typicode.com/posts/2").mock(
        return_value=httpx.Response(200, json={"id": 2, "title": "two"})
    )
    planner = CountingPlannerModel()
    app = create_app(
        _settings(tmp_path, "executions.sqlite3"),
        planner_model=planner,
        http_client=httpx.AsyncClient(timeout=2),
    )

    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = await client.post("/api/v1/runbooks", json=_create_body())
            assert created.status_code == 201
            runbook = created.json()
            runbook_id = runbook["id"]
            stored_plan = runbook["plan"]
            assert stored_plan["inputs"][0]["name"] == "post_id"
            assert stored_plan["steps"][0]["url"].endswith("/{{input.post_id}}")
            assert runbook["input_count"] == 1
            assert runbook["step_count"] == 1
            assert runbook["methods"] == ["GET"]
            assert runbook["domains"] == ["jsonplaceholder.typicode.com"]

            updated = await client.patch(
                f"/api/v1/runbooks/{runbook_id}",
                json={"name": "Favorite post lookup", "is_favorite": True},
            )
            assert updated.status_code == 200
            assert updated.json()["name"] == "Favorite post lookup"
            assert updated.json()["is_favorite"] is True
            assert updated.json()["plan"] == stored_plan

            listed = await client.get("/api/v1/runbooks")
            read = await client.get(f"/api/v1/runbooks/{runbook_id}")
            assert listed.json()[0]["id"] == runbook_id
            assert read.json()["id"] == runbook_id

            missing = await client.post(
                f"/api/v1/runbooks/{runbook_id}/execute", json={"inputs": {}}
            )
            extra = await client.post(
                f"/api/v1/runbooks/{runbook_id}/execute",
                json={"inputs": {"post_id": 1, "api_key": "never store this"}},
            )
            assert missing.status_code == 422
            assert extra.status_code == 422

            first = await client.post(
                f"/api/v1/runbooks/{runbook_id}/execute",
                json={"inputs": {"post_id": 1}},
            )
            second = await client.post(
                f"/api/v1/runbooks/{runbook_id}/execute",
                json={"inputs": {"post_id": 2}},
            )
            assert first.status_code == 202
            assert second.status_code == 202
            first_workflow_id = first.json()["id"]
            second_workflow_id = second.json()["id"]

            first_workflow = await client.get(f"/api/v1/workflows/{first_workflow_id}")
            second_workflow = await client.get(f"/api/v1/workflows/{second_workflow_id}")
            assert first_workflow.json()["status"] == "COMPLETED"
            assert second_workflow.json()["status"] == "COMPLETED"
            assert first_workflow.json()["steps"][0]["url"].endswith("/posts/1")
            assert second_workflow.json()["steps"][0]["url"].endswith("/posts/2")

            async with app.state.database.session_factory() as session:
                associations = list(
                    (
                        await session.execute(
                            select(RunbookExecution).order_by(RunbookExecution.created_at)
                        )
                    ).scalars()
                )
            assert len(associations) == 2
            assert {str(association.runbook_id) for association in associations} == {runbook_id}
            assert [association.input_values for association in associations] == [
                {"post_id": 1},
                {"post_id": 2},
            ]

            removed = await client.delete(f"/api/v1/runbooks/{runbook_id}")
            retained_first = await client.get(f"/api/v1/workflows/{first_workflow_id}")
            retained_second = await client.get(f"/api/v1/workflows/{second_workflow_id}")
            assert removed.status_code == 204
            assert retained_first.status_code == 200
            assert retained_second.status_code == 200
            assert (await client.get(f"/api/v1/runbooks/{runbook_id}")).status_code == 404

    assert planner.call_count == 0
    assert post_one.call_count == 1
    assert post_two.call_count == 1


@respx.mock
async def test_mutating_runbook_requires_confirmation_and_executes_when_confirmed(tmp_path):
    create_post = respx.post("https://jsonplaceholder.typicode.com/posts").mock(
        return_value=httpx.Response(201, json={"id": 101})
    )
    planner = CountingPlannerModel(MUTATING_PLAN)
    app = create_app(
        _settings(tmp_path, "mutations.sqlite3"),
        planner_model=planner,
        http_client=httpx.AsyncClient(timeout=2),
    )

    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            preview = await client.post(
                "/api/v1/runbooks/preview", json={"prompt": "Create a post"}
            )
            assert preview.status_code == 200
            assert preview.json()["risk"] == {
                "requires_confirmation": True,
                "methods": ["POST"],
                "domains": ["jsonplaceholder.typicode.com"],
                "mutating_steps": [1],
            }

            created = await client.post("/api/v1/runbooks", json=_create_body(MUTATING_PLAN))
            assert created.status_code == 201
            runbook_id = created.json()["id"]
            assert created.json()["requires_confirmation"] is True

            rejected = await client.post(
                f"/api/v1/runbooks/{runbook_id}/execute",
                json={"inputs": {}, "confirm_mutations": False},
            )
            assert rejected.status_code == 409
            assert "preview token" in rejected.json()["detail"]
            assert create_post.call_count == 0
            assert (await client.get("/api/v1/workflows")).json() == []

            exact_preview = await client.post(
                f"/api/v1/runbooks/{runbook_id}/preview",
                json={"inputs": {}},
            )
            assert exact_preview.status_code == 200
            assert (
                exact_preview.json()["steps"][0]["resolved_url"] == MUTATING_PLAN["steps"][0]["url"]
            )
            assert exact_preview.json()["steps"][0]["payload"] == {"title": "A reusable runbook"}

            accepted = await client.post(
                f"/api/v1/runbooks/{runbook_id}/execute",
                json={"inputs": {}, "preview_token": exact_preview.json()["preview_token"]},
            )
            assert accepted.status_code == 202
            workflow = await client.get(f"/api/v1/workflows/{accepted.json()['id']}")
            assert workflow.json()["status"] == "COMPLETED"
            assert workflow.json()["steps"][0]["response_status"] == 201

    assert planner.call_count == 1
    assert create_post.call_count == 1


TRUSTED_PLAN = {
    "inputs": [
        {
            "name": "post_id",
            "label": "Post ID",
            "type": "integer",
            "required": True,
        }
    ],
    "steps": [
        {
            "step_order": 1,
            "description": "Fetch post",
            "method": "GET",
            "url": "https://api.example.test/posts/{{input.post_id}}",
            "headers": {"X-Trace": "ordinary-request-data"},
            "assertions": [
                {
                    "path": "$.id",
                    "operator": "equals",
                    "expected": "{{input.post_id}}",
                    "description": "Requested post is returned",
                },
                {"path": "$.title", "operator": "exists"},
            ],
        },
        {
            "step_order": 2,
            "description": "Fetch public status",
            "method": "GET",
            "url": "https://public.example.test/status",
        },
    ],
    "output_mapping": {
        "post_id": "{{step_1.output.id}}",
        "title": "{{step_1.output.title}}",
    },
}


@respx.mock
async def test_bound_execution_history_workflow_context_and_sanitized_export(tmp_path):
    connection_secret = "intentional-bound-connection-test-secret"
    planner = CountingPlannerModel()
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'trusted.sqlite3'}",
        auto_create_tables=True,
        APILOOM_CONNECTION_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
        retry_min_wait_seconds=0,
        retry_max_wait_seconds=0,
    )
    first = respx.get("https://api.example.test/posts/1").mock(
        return_value=httpx.Response(200, json={"id": 1, "title": "one"})
    )
    second = respx.get("https://api.example.test/posts/2").mock(
        return_value=httpx.Response(200, json={"id": 2, "title": "two"})
    )
    public = respx.get("https://public.example.test/status").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    app = create_app(
        settings,
        planner_model=planner,
        http_client=httpx.AsyncClient(timeout=2),
    )

    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            connection_response = await client.post(
                "/api/v1/connections",
                json={
                    "name": "Example authenticated API",
                    "allowed_origin": "https://api.example.test",
                    "auth_type": "API_KEY",
                    "header_name": "X-Connection-Key",
                    "secret": connection_secret,
                },
            )
            assert connection_response.status_code == 201
            connection_id = connection_response.json()["id"]

            created = await client.post(
                "/api/v1/runbooks",
                json={
                    **_create_body(TRUSTED_PLAN),
                    "connection_ids": [connection_id],
                },
            )
            assert created.status_code == 201
            runbook = created.json()
            runbook_id = runbook["id"]
            assert runbook["connections"] == [connection_response.json()]
            assert connection_secret not in created.text

            workflow_ids = []
            for post_id in (1, 2):
                accepted = await client.post(
                    f"/api/v1/runbooks/{runbook_id}/execute",
                    json={"inputs": {"post_id": post_id}},
                )
                assert accepted.status_code == 202
                assert accepted.json()["runbook_context"]["runbook_id"] == runbook_id
                workflow_ids.append(accepted.json()["id"])

            workflow = await client.get(f"/api/v1/workflows/{workflow_ids[0]}")
            assert workflow.status_code == 200
            workflow_json = workflow.json()
            assert workflow_json["status"] == "COMPLETED"
            assert workflow_json["result"] == {"post_id": 1, "title": "one"}
            assert workflow_json["runbook_context"] == {
                "runbook_id": runbook_id,
                "runbook_name": "Post lookup",
                "input_values": {"post_id": 1},
            }
            assert [item["passed"] for item in workflow_json["steps"][0]["assertions"]] == [
                True,
                True,
            ]
            assert workflow_json["steps"][0]["headers"] == {
                "X-Trace": "ordinary-request-data",
                "X-Connection-Key": "[REDACTED]",
            }
            assert connection_secret not in workflow.text

            assert first.calls[0].request.headers["X-Connection-Key"] == connection_secret
            assert second.calls[0].request.headers["X-Connection-Key"] == connection_secret
            for call in public.calls:
                assert "X-Connection-Key" not in call.request.headers

            history = await client.get(f"/api/v1/runbooks/{runbook_id}/executions")
            assert history.status_code == 200
            history_json = history.json()
            assert [item["workflow_id"] for item in history_json] == list(reversed(workflow_ids))
            assert [item["input_values"] for item in history_json] == [
                {"post_id": 2},
                {"post_id": 1},
            ]
            assert history_json[0]["result"] == {"post_id": 2, "title": "two"}
            assert history_json[0]["step_count"] == 2
            assert history_json[0]["duration_ms"] is not None
            invalid_low = await client.get(f"/api/v1/runbooks/{runbook_id}/executions?limit=0")
            invalid_high = await client.get(f"/api/v1/runbooks/{runbook_id}/executions?limit=101")
            assert invalid_low.status_code == 422
            assert invalid_high.status_code == 422

            exported = await client.get(f"/api/v1/runbooks/{runbook_id}/export")
            assert exported.status_code == 200
            export_json = exported.json()
            assert set(export_json) == {
                "schema_version",
                "name",
                "description",
                "source_prompt",
                "plan",
                "export_kind",
                "privacy_warning",
            }
            assert export_json["schema_version"] == 1
            assert "connections" not in exported.text
            assert connection_id not in exported.text
            assert connection_secret not in exported.text

    assert planner.call_count == 0
    assert first.call_count == second.call_count == 1
    assert public.call_count == 2


async def test_runbook_binding_validation_is_transactional_and_decryption_preflights(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'binding-validation.sqlite3'}",
        auto_create_tables=True,
        APILOOM_CONNECTION_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
    )
    app = create_app(settings, http_client=httpx.AsyncClient(timeout=2))
    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            connection = await client.post(
                "/api/v1/connections",
                json={
                    "name": "Wrong origin",
                    "allowed_origin": "https://other.example.test",
                    "auth_type": "BEARER",
                    "secret": "intentional-preflight-test-secret",
                },
            )
            connection_id = connection.json()["id"]
            mismatch = await client.post(
                "/api/v1/runbooks",
                json={**_create_body(), "connection_ids": [connection_id]},
            )
            assert mismatch.status_code == 422
            assert (await client.get("/api/v1/runbooks")).json() == []

            matching_plan = {
                "inputs": [],
                "steps": [
                    {
                        "step_order": 1,
                        "description": "Fetch",
                        "method": "GET",
                        "url": "https://other.example.test/data",
                    }
                ],
            }
            created = await client.post(
                "/api/v1/runbooks",
                json={
                    **_create_body(matching_plan),
                    "connection_ids": [connection_id],
                },
            )
            assert created.status_code == 201
            app.state.settings.connection_encryption_key = None
            rejected = await client.post(
                f"/api/v1/runbooks/{created.json()['id']}/execute",
                json={"inputs": {}},
            )
            assert rejected.status_code == 503
            assert (await client.get("/api/v1/workflows")).json() == []


@respx.mock
async def test_failed_assertion_is_exposed_as_concise_workflow_and_history_result(tmp_path):
    upstream = respx.get("https://api.example.test/records/7").mock(
        return_value=httpx.Response(200, json={"id": 8, "value": "inspectable"})
    )
    app = create_app(
        _settings(tmp_path, "failed-assertion.sqlite3"),
        http_client=httpx.AsyncClient(timeout=2),
    )
    failing_plan = {
        "inputs": [{"name": "record_id", "label": "Record ID", "type": "integer"}],
        "steps": [
            {
                "step_order": 1,
                "description": "Fetch record",
                "method": "GET",
                "url": "https://api.example.test/records/{{input.record_id}}",
                "assertions": [
                    {
                        "path": "$.id",
                        "operator": "equals",
                        "expected": "{{input.record_id}}",
                    }
                ],
            }
        ],
    }
    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = await client.post(
                "/api/v1/runbooks",
                json={**_create_body(failing_plan), "connection_ids": []},
            )
            accepted = await client.post(
                f"/api/v1/runbooks/{created.json()['id']}/execute",
                json={"inputs": {"record_id": 7}},
            )
            workflow = await client.get(f"/api/v1/workflows/{accepted.json()['id']}")
            body = workflow.json()
            assert body["status"] == "FAILED"
            assert body["steps"][0]["response_status"] == 200
            assert body["steps"][0]["output_data"] == {
                "id": 8,
                "value": "inspectable",
            }
            assert body["steps"][0]["assertions"][0]["passed"] is False
            assert body["result"]["error"] == "assertion_failed"
            assert body["result"]["failed_step"] == 1
            assert "response" not in body["result"]

            history = await client.get(f"/api/v1/runbooks/{created.json()['id']}/executions")
            assert history.json()[0]["result"] == body["result"]

    assert upstream.call_count == 1


async def test_private_literal_destinations_are_rejected_before_save_or_preview(tmp_path):
    app = create_app(_settings(tmp_path, "private-policy.sqlite3"), http_client=httpx.AsyncClient())
    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            for destination in (
                "http://127.0.0.1/data",
                "http://169.254.169.254/latest",
                "http://10.0.0.1/data",
            ):
                body = _create_body(
                    {
                        "inputs": [],
                        "steps": [
                            {
                                "step_order": 1,
                                "description": "Unsafe",
                                "method": "GET",
                                "url": destination,
                            }
                        ],
                    }
                )
                assert (await client.post("/api/v1/runbooks", json=body)).status_code == 422


async def test_connection_free_export_rejects_literal_secret_values_and_payload_keys(tmp_path):
    app = create_app(_settings(tmp_path, "export-secrets.sqlite3"), http_client=httpx.AsyncClient())
    plan = {
        "inputs": [],
        "steps": [
            {
                "step_order": 1,
                "description": "Unsafe literal",
                "method": "POST",
                "url": "https://api.example.test/data",
                "headers": {"X-Custom": "sk-live-literal-secret"},
                "payload": {"api_key": "literal-payload-secret"},
            }
        ],
    }
    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = await client.post("/api/v1/runbooks", json=_create_body(plan))
            assert created.status_code == 201
            exported = await client.get(f"/api/v1/runbooks/{created.json()['id']}/export")
            assert exported.status_code == 422
            assert "sk-live" not in exported.text
