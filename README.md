# APILoom

<p align="center">
  <strong>A resilient, unattended LLM workflow automation engine for multi-step REST operations.</strong>
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-Async-009688?logo=fastapi&logoColor=white">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-Audit%20Store-4169E1?logo=postgresql&logoColor=white">
  <img alt="Docker" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
  <img alt="Kubernetes" src="https://img.shields.io/badge/Kubernetes-HPA-326CE5?logo=kubernetes&logoColor=white">
</p>

APILoom converts natural-language requests into validated REST API directed acyclic graphs (DAGs),
executes them asynchronously, passes structured output between steps, recovers from transient upstream
failures, and persists an inspectable audit timeline. It is designed to demonstrate how LLM planning
can be bounded by deterministic schemas and production-oriented execution controls.

## Why APILoom

Most API automation requires a developer to predefine every sequence. APILoom separates intent from
execution:

1. A user describes the desired multi-step operation in plain language.
2. LangChain asks OpenAI for a structured `WorkflowPlan` rather than free-form text.
3. Pydantic validates step order, dependencies, HTTP methods, and the resulting DAG.
4. An async HTTPX executor interpolates previous JSON outputs into downstream requests.
5. Tenacity retries transient failures with exponential backoff.
6. PostgreSQL records workflow state, requests, responses, retry warnings, and errors.

The result is an unattended execution path with observable, queryable failure behavior instead of an
opaque LLM-generated script.

## Architecture

```mermaid
flowchart LR
    U["Natural-language prompt"] --> API["FastAPI workflow API"]
    API --> P["LangChain / OpenAI planner"]
    P --> V["Pydantic-validated REST DAG"]
    V --> E["Async HTTPX executor"]
    E --> I["Variable interpolation"]
    I --> R["External REST API"]
    R -->|"429, 5xx, or timeout"| T["Tenacity exponential backoff"]
    T --> R
    R -->|"JSON response"| E
    API --> DB[("PostgreSQL")]
    P --> DB
    E --> DB
    T --> DB
```

Workflow state is deliberately small and explicit:

```text
PENDING  ──►  RUNNING  ──►  COMPLETED
                    └──►  FAILED
```

All terminal failures are persisted. A malformed plan, missing interpolation value, invalid URL,
non-object JSON response, exhausted retry budget, or non-retryable HTTP error marks the workflow as
`FAILED` without crashing the API process.

## Key features

- **Agentic REST planning** — LangChain `with_structured_output` and OpenAI function calling produce
  a Pydantic-validated `WorkflowPlan`.
- **Validated DAGs** — steps must be sequential, and dependencies can only reference earlier steps.
- **Dynamic variable passing** — values such as `{{step_1.output.user_id}}` work in URLs, headers,
  nested dictionaries, and lists while preserving whole-token JSON types.
- **Async HTTP execution** — a shared HTTPX client performs arbitrary `GET`, `POST`, `PUT`, `PATCH`,
  and `DELETE` requests without blocking FastAPI.
- **Resilient retries** — timeouts, transport errors, HTTP 429, and 5xx responses retry with bounded
  Tenacity exponential backoff.
- **Graceful fallbacks** — malformed LLM plans and malformed REST responses become persisted failure
  states and error-level audit entries.
- **PostgreSQL observability** — SQLModel/AsyncPG stores workflow status, interpolated request data,
  response payloads, and chronological audit logs.
- **Container-first delivery** — Docker Compose starts the API and PostgreSQL with health-gated
  dependencies on host port `8001`.
- **Kubernetes operations** — rolling updates, liveness/readiness probes, resource boundaries, and a
  CPU-based HPA support managed rollouts and service-level self-healing.
- **Deterministic offline proof** — `scripts/e2e_demo.py` demonstrates interpolation, 503 recovery,
  persistence, and audit logging without an OpenAI key or external endpoint.

## Technology stack

| Layer | Technology |
|---|---|
| API | Python 3.11+, async FastAPI, Uvicorn |
| Planning | LangChain, OpenAI structured function calling, Pydantic |
| Execution | Async HTTPX, Tenacity |
| Persistence | PostgreSQL, SQLModel, SQLAlchemy async, AsyncPG |
| Testing | Pytest, Pytest-Asyncio, RESPX, ASGI Lifespan |
| Runtime | Docker, Docker Compose |
| Orchestration | Kubernetes Deployment, Service, HPA |

## Quickstart

### 1. Run with Docker Compose

Prerequisites: Docker with Compose and an OpenAI API key.

```bash
cp .env.example .env
# Replace OPENAI_API_KEY in .env with your key.
docker compose up -d --build
docker compose ps
```

APILoom is exposed on host port **8001**, leaving host port 8000 available to other applications:

```bash
curl http://localhost:8001/healthz
curl http://localhost:8001/readiness
```

Submit a two-step live workflow. Both `prompt` and `user_prompt` are accepted:

```bash
curl -X POST http://localhost:8001/api/v1/workflows \
  -H 'Content-Type: application/json' \
  -d '{
    "user_prompt": "First GET https://jsonplaceholder.typicode.com/posts/1. Then GET https://jsonplaceholder.typicode.com/users/{{step_1.output.userId}} using the userId from step 1."
  }'
```

Use the returned UUID to inspect status and logs:

```bash
curl http://localhost:8001/api/v1/workflows/<workflow-id>
curl http://localhost:8001/api/v1/workflows/<workflow-id>/logs
```

Stop the local stack without deleting PostgreSQL data:

```bash
docker compose down
```

### 2. Run the automated test suite

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
pytest -v
```

The suite covers:

- structured planner validation and controlled LLM-schema failures;
- multi-step DAG execution and output interpolation;
- HTTP 429, 500, and 503 recovery;
- transport timeout recovery and exponential wait progression;
- malformed JSON fallback and persisted `FAILED` status;
- API aliases, health probes, workflow status, and audit endpoints.

### 3. Run the offline resilience proof

```bash
python scripts/e2e_demo.py
```

The script runs an isolated in-process FastAPI application with a temporary SQLite database, a
deterministic structured planner, and RESPX endpoints. It injects a 503 into step 1, confirms the
retry, interpolates the returned `user_id` into step 2, prints the audit timeline, and exits nonzero
if any assertion fails. It does not use port 8001, PostgreSQL, an OpenAI key, or the public internet.

### 4. Deploy to Kubernetes

The manifests expect an external PostgreSQL service and a Secret named `apiloom-secrets`. Build and
publish the image referenced by `k8s/deployment.yaml`, then create the Secret and apply the directory:

```bash
kubectl create secret generic apiloom-secrets \
  --from-literal=database-url='postgresql+asyncpg://user:password@postgres:5432/apiloom' \
  --from-literal=openai-api-key='replace-with-openai-api-key'

kubectl apply -f k8s/
kubectl rollout status deployment/apiloom
kubectl get pods,service,hpa -l app.kubernetes.io/name=apiloom
```

The production manifests provide:

- two baseline replicas and zero-unavailable rolling updates;
- `/healthz` liveness and `/readiness` database-readiness probes;
- CPU/memory requests and limits;
- required Secret references for `DATABASE_URL` and `OPENAI_API_KEY`;
- a ClusterIP Service on port 80 targeting container port 8000;
- HPA scaling from 2 to 10 replicas at 70% average CPU utilization.

## API reference

| Method | Endpoint | Purpose | Success |
|---|---|---|---|
| `POST` | `/api/v1/workflows` | Accept `prompt` or `user_prompt`, persist the workflow, and start background execution | `202` |
| `GET` | `/api/v1/workflows/{id}` | Return live status, interpolated requests, response codes, and step outputs | `200` |
| `GET` | `/api/v1/workflows/{id}/logs` | Return chronological INFO/WARN/ERROR audit entries | `200` |
| `GET` | `/healthz` | Process liveness probe | `200` |
| `GET` | `/readiness` | Database connectivity readiness probe | `200` or `503` |

### Create-workflow request

```json
{
  "prompt": "Create a resource, then fetch it using {{step_1.output.id}}"
}
```

`user_prompt` is an equivalent input alias. Whitespace-only prompts return `422`.

### Workflow response shape

```json
{
  "id": "00000000-0000-0000-0000-000000000000",
  "user_prompt": "...",
  "status": "COMPLETED",
  "created_at": "2026-01-01T00:00:00Z",
  "updated_at": "2026-01-01T00:00:02Z",
  "steps": [
    {
      "step_order": 1,
      "method": "POST",
      "url": "https://api.example.test/resources",
      "response_status": 201,
      "output_data": {"id": "resource-123"}
    }
  ]
}
```

## Persistence model

| Table | Responsibility |
|---|---|
| `workflows` | User intent, lifecycle status, and timestamps |
| `execution_steps` | Ordered method, URL, headers, payload, response status, and JSON output |
| `audit_logs` | Timestamped workflow/step INFO, WARN, and ERROR events |

Tables are created at startup when `AUTO_CREATE_TABLES=true`. Production teams can replace startup
creation with a migration workflow while keeping the same SQLModel metadata.

## Configuration

| Variable | Default | Description |
|---|---:|---|
| `ENVIRONMENT` | `development` | Runtime environment label |
| `DATABASE_URL` | SQLite fallback | Async SQLAlchemy URL; Compose uses PostgreSQL/AsyncPG |
| `OPENAI_API_KEY` | none | Required for live LLM planning; never commit it |
| `OPENAI_MODEL` | `gpt-4.1-mini` | OpenAI planner model |
| `AUTO_CREATE_TABLES` | `true` | Create registered SQLModel tables during startup |
| `HTTP_TIMEOUT_SECONDS` | `20` | Per-request HTTPX timeout |
| `MAX_RETRY_ATTEMPTS` | `4` | Total attempts for retryable requests |
| `RETRY_MIN_WAIT_SECONDS` | `0.1` | Initial exponential retry delay |
| `RETRY_MAX_WAIT_SECONDS` | `8` | Maximum retry delay |

## Project structure

```text
.
├── app/
│   ├── agent/              # Structured planner, executor, and retry policy
│   ├── api/v1/             # Workflow API routes and schemas
│   ├── core/               # Settings and async database lifecycle
│   ├── db/                 # SQLModel persistence models
│   └── main.py             # FastAPI application factory and health probes
├── k8s/                    # Deployment, ClusterIP Service, and HPA
├── scripts/e2e_demo.py     # Isolated end-to-end resilience proof
├── tests/                  # Planner, executor, fallback, and API tests
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

## Reliability and security boundaries

- Request URLs must be absolute HTTP or HTTPS URLs. For untrusted users, add an outbound host allowlist
  or cluster egress policy to prevent server-side request forgery against internal services.
- Headers and payloads are intentionally persisted for auditability. Do not place long-lived secrets in
  workflow prompts or generated request bodies unless the storage policy permits it.
- HTTP retries make individual steps resilient to transient upstream failures. FastAPI background tasks
  are process-local; durable replay across a hard pod termination requires a queue/worker extension.
- Kubernetes liveness restores failed service pods, readiness removes unhealthy pods from traffic, and
  the HPA scales healthy replicas. These controls complement but do not replace durable job delivery.

## Verification snapshot

The repository's automated suite and offline demo are designed to run without network access. Before
publishing a change:

```bash
pytest -v
python scripts/e2e_demo.py
docker compose config --quiet
```

For Kubernetes changes, validate the complete directory against a cluster or an offline Kubernetes
JSON-schema validator before applying it.
