# ⚡ APILoom

## Local-first AI API runbooks with reviewed execution

[![Version](https://img.shields.io/badge/version-0.1.0--alpha-7c3aed)](https://github.com/harshvardhan579/apiloom/releases/tag/v0.1.0-alpha)
[![Python 3.11](https://img.shields.io/badge/python-3.11-3776ab?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI 0.141](https://img.shields.io/badge/FastAPI-0.141-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Next.js 16](https://img.shields.io/badge/Next.js-16-black?logo=next.js)](https://nextjs.org/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169e1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ed?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![CI](https://github.com/harshvardhan579/apiloom/actions/workflows/ci.yml/badge.svg)](https://github.com/harshvardhan579/apiloom/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

APILoom v0.1.0-alpha is an experimental, local-first developer tool for turning plain-English REST procedures into reviewed, reusable runbooks. Describe a procedure, review its Pydantic-validated plan and outgoing requests, save it, then execute it with typed inputs, safety controls, and a PostgreSQL audit trail.

> **Alpha scope:** APILoom is self-hosted for a single-user trust model on one machine. It is not a production SaaS, public-internet service, durable distributed worker, parallel scheduler, multi-tenant platform, or Kubernetes deployment.

![APILoom Studio showing a reusable two-step GET runbook, typed input count, search, favorites, and run controls](assets/screenshots/studio.png)

## Why APILoom?

One-off API scripts are difficult to review before they run, awkward to reuse with new inputs, and rarely leave a useful operational record. APILoom separates planning from execution: the plan becomes a saved runbook, runtime inputs are validated, destinations are checked, mutations require explicit review, and every run produces inspectable history.

## How it works

```mermaid
flowchart LR
    Browser["Browser / Next.js Studio"] --> API["FastAPI"]
    API --> Planner["OpenAI structured planner"]
    Planner --> Schema["Pydantic-validated plan"]
    Schema --> Runbook["Saved runbook"]
    Runbook --> Preview["Request preview"]
    Preview --> Executor["Guarded HTTPX executor"]
    Executor --> Targets["Target REST APIs"]
    Executor --> History["PostgreSQL history and audit"]
    Vault["Encrypted connection vault"] --> Executor
    Policy["Outbound destination policy"] --> Preview
    Policy --> Executor
```

The planner uses OpenAI-backed function calling and validates the result into a typed workflow schema. Planning is optional after a runbook has been saved. APILoom validates dependencies and executes steps sequentially in v0.1; it does not schedule branches in parallel.

## Product tour

### Review outgoing requests

Typed inputs are resolved before execution. Preview validates destination policy without sending an HTTP request to a target API, shows masked connection headers, and explains retry behavior. Mutations cannot depend on earlier step outputs, so their full outgoing request is reviewable before one-use approval. Safe steps that depend on earlier responses resolve those values during execution.

![Exact request review showing a typed integer input, resolved public URL, allowed destination, empty masked headers and payload, and retry policy](assets/screenshots/request-review.png)

### Follow a completed workflow

The execution view combines a React Flow dependency graph, per-step HTTP status and assertions, the final outcome, retry and duration data, and a chronological audit stream.

![Completed two-step GET workflow with both nodes returning HTTP 200, passing assertions, output interpolation, and audit events](assets/screenshots/workflow-execution.png)

## Key capabilities

### Planning and reuse

- OpenAI-backed function calling validated into a Pydantic workflow schema
- Reusable, deterministic saved runbooks
- Typed inputs with constraints, defaults, and enums
- Input and prior-step output interpolation

### Safe execution

- Resolved request preview before execution
- One-use mutation approval bound to the plan revision, input digest, and connection versions
- SSRF-aware DNS and destination policy, rechecked at connection time
- Exact-origin encrypted API connections and masked credential previews
- Idempotency-aware retries, bounded requests/responses, cancellation, and total deadlines
- Explicit `UNKNOWN_OUTCOME` handling when an in-flight mutation may have reached its target

### Visibility and lifecycle

- React Flow execution graph and step inspector
- Assertions, outcomes, retry counts, durations, and chronological audit logs
- PostgreSQL execution history, retention purge, and deletion controls
- Alembic migrations, startup recovery, health, and readiness diagnostics

## Security and privacy model

- Docker Compose binds the Studio and API to loopback by default; PostgreSQL is not published to the host.
- APILoom is not designed for public internet exposure. Configure the optional `APILOOM_API_TOKEN` even on a local machine.
- A prompt is sent to the configured OpenAI model only during **Create with AI** planning. Saved runbooks can be previewed and executed without another planner call.
- Target APIs are contacted only during execution. Preview may perform DNS resolution to validate destinations but does not send a target HTTP request.
- Local PostgreSQL stores prompts, runbook plans, resolved runtime inputs and URLs, payloads, bounded results, assertions, and audit history. Sensitive header names and injected connection values are redacted.
- Connection secrets are encrypted at rest with Fernet and bound to exact origins. Protection still depends on the local host, process, and encryption key remaining secure.
- Private, loopback, link-local, metadata, multicast, unspecified, reserved, and other non-public destinations are denied unless an administrator deliberately allowlists an exact private origin. Metadata destinations remain forbidden.
- Redirects are not followed. URL authorities cannot be interpolated, and transport-managed or hop-by-hop headers are rejected.
- Export excludes connection credentials and execution history and is refused when limited heuristics detect likely literal secrets in plan headers or payloads. Always inspect exports.
- Review every outgoing request before running it, especially mutations and cross-origin data flows.

See [SECURITY.md](SECURITY.md) for reporting guidance.

## Quickstart

Prerequisites: Git, Docker Desktop or Docker Engine, and Docker Compose v2.

```bash
git clone https://github.com/harshvardhan579/apiloom.git
cd apiloom
cp .env.example .env
chmod 600 .env
```

Generate a Fernet key:

```bash
docker run --rm python:3.11-slim sh -c \
  'pip install --quiet cryptography && python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
```

Put the generated value in `.env` as `APILOOM_CONNECTION_ENCRYPTION_KEY`. Generate an optional local API token with `openssl rand -hex 32` and set `APILOOM_API_TOKEN`. Replace `OPENAI_API_KEY` with a real key to enable AI planning, or leave it blank to use only existing/API-created runbooks. Never expose either secret through a `NEXT_PUBLIC_*` variable.

```bash
docker compose up -d --build
docker compose ps
curl http://localhost:8001/healthz
curl http://localhost:8001/readiness
```

- Studio: [http://localhost:3000](http://localhost:3000)
- API: [http://localhost:8001](http://localhost:8001)
- Interactive API docs: [http://localhost:8001/docs](http://localhost:8001/docs)

The one-shot `migrate` service upgrades the schema before the API starts. A useful first workflow is: open **Create with AI**, request “Get a JSONPlaceholder post by a typed integer `post_id`, then get its author from the first response,” inspect the plan, save it, enter `1`, preview the requests, and run it. This uses public GET requests only.

## Running a workflow

A **runbook** is the saved, reusable plan. A **workflow** is one execution of that plan with a particular set of inputs, resolved requests, outputs, and audit events.

For example:

1. Use **Create with AI** to author a “Post → Author” GET plan.
2. Review the structured steps and save the runbook.
3. Enter a typed `post_id` such as `1`.
4. Review the resolved destinations and requests.
5. Run the workflow.
6. Inspect the graph, step responses, assertions, final outcome, and audit stream.

For a mutation, APILoom requires the short-lived `preview_token` returned by preview. The token is single-use and invalidated by changes to the plan, resolved inputs, or bound connection versions.

## Testing

### Backend

```bash
python3.11 -m venv .venv
./.venv/bin/pip install --require-hashes -r requirements-dev.lock
./.venv/bin/ruff check app tests
./.venv/bin/mypy app
./.venv/bin/pytest --cov=app --cov-report=term-missing --cov-fail-under=80
./.venv/bin/bandit -q -r app -x tests
./.venv/bin/pip-audit -r requirements.lock --require-hashes
```

The default suite uses SQLite for isolation and skips the marked real-PostgreSQL case. Run that case against a disposable tmpfs database, with all migrations applied and no persistent-volume access:

```bash
./scripts/test_postgres_integration.sh
```

Run the deterministic mutation-deadline regression 50 times:

```bash
for iteration in {1..50}; do
  ./.venv/bin/pytest -q \
    tests/test_execution_safety.py::test_deadline_during_mutation_records_unknown_outcome
done
```

The offline resilience demo uses mocked target APIs and makes no OpenAI call:

```bash
./.venv/bin/python scripts/e2e_demo.py
```

### Frontend

```bash
cd frontend
npm ci
npm audit --audit-level=high
npm test
npm run typecheck
npm run lint
npm run build
```

### Compose

```bash
docker compose config --quiet
docker compose build
docker compose up -d --wait
docker compose ps
```

## API reference

All routes except health, readiness, OpenAPI schema, and local docs require the configured token.

| Method | Route | Purpose |
|---|---|---|
| `GET` | `/healthz`, `/readiness` | Process and database diagnostics |
| `POST` | `/api/v1/runbooks/preview` | Create an AI-planned preview; no target request |
| `POST`, `GET` | `/api/v1/runbooks` | Save and list runbooks |
| `GET`, `PATCH`, `DELETE` | `/api/v1/runbooks/{id}` | Read, revise, or delete a runbook |
| `POST` | `/api/v1/runbooks/{id}/preview` | Resolve inputs, validate destinations, and issue review approval |
| `POST` | `/api/v1/runbooks/{id}/execute` | Execute a reviewed saved runbook |
| `GET` | `/api/v1/runbooks/{id}/executions` | Read bounded execution history |
| `GET` | `/api/v1/runbooks/{id}/export` | Export the connection-free plan |
| `POST`, `GET` | `/api/v1/connections` | Create and list write-only encrypted connections |
| `PATCH`, `DELETE` | `/api/v1/connections/{id}` | Update or delete a connection |
| `GET`, `DELETE` | `/api/v1/workflows/{id}` | Inspect or delete terminal workflow history |
| `GET` | `/api/v1/workflows/{id}/logs` | Read chronological audit events |
| `POST` | `/api/v1/workflows/{id}/cancel` | Request cooperative cancellation |
| `POST` | `/api/v1/workflows/purge` | Purge terminal history older than the retention window |
| `POST` | `/api/v1/workflows` | Disabled compatibility route; always returns `410 Gone` |

## Implementation notes

- Dependencies must point backward and form a valid acyclic plan; execution is sequential in step order.
- The worker runs inside the API process. Shutdown interrupts active work, and startup reconciliation marks stale active workflows `INTERRUPTED`.
- Alembic owns schema creation and upgrades. Normal release startup does not auto-create tables.
- Encrypted connections are exact-origin-bound. Decrypted headers are held in memory for a submitted run and are never returned by the API.
- Mutation preview approval binds the saved plan revision, resolved input digest, and connection versions; approval is short-lived and one-use.
- Safe methods retry transient failures and selected statuses within bounds. Mutations retry only when explicitly enabled with an idempotency key or an idempotent-operation declaration.
- If a mutation is interrupted after transmission may have begun, APILoom records `UNKNOWN_OUTCOME` instead of pretending it failed safely.

## Known limitations

- Alpha software with a local-first, single-user trust model
- Sequential execution only; no parallel dependency scheduling
- In-process jobs are interrupted by shutdown and are not a durable queue
- Primarily JSON REST requests and JSON object/array responses
- No hosted service or supported public-internet exposure
- Kubernetes is unsupported in this release; see [k8s/UNSUPPORTED.md](k8s/UNSUPPORTED.md)
- An OpenAI key is needed only for AI planning
- No scheduling, webhooks, OAuth flow, team accounts, RBAC, or billing system

## Data, backup, upgrade, and uninstall

Back up outside the repository before migrations, and keep the Fernet key in a separate secure backup. Losing the key makes saved connection credentials unrecoverable.

```bash
mkdir -p ../apiloom-backups
docker compose exec -T db pg_dump -U apiloom -d apiloom -Fc \
  > ../apiloom-backups/apiloom.dump
docker compose run --rm migrate alembic current
docker compose run --rm migrate alembic upgrade head
```

Schema head is `0003_legacy_runbook_input_types`. That migration preserves legacy runbook input fields, infers types only from unambiguous defaults, and rotates affected plan revisions so stale approvals cannot authorize changed definitions.

For a deliberate in-place restore, first stop the API, then use `pg_restore --clean --if-exists` against `apiloom`, and restart migration/API/frontend services. Test restores before depending on them.

```bash
docker compose stop api
docker compose exec -T db pg_restore -U apiloom -d apiloom --clean --if-exists \
  < ../apiloom-backups/apiloom.dump
docker compose up -d migrate api frontend
```

Normal lifecycle commands preserve the named PostgreSQL volume:

```bash
docker compose stop
docker compose start
docker compose down
```

**Warning:** `docker compose down -v` permanently destroys local runbooks, encrypted connections, workflow history, and audit records. Use it only when intentional data loss is acceptable.

## Roadmap

- Manual and importable runbook editor
- Durable external worker
- More authentication and payload types
- Parallel dependency scheduling
- A broader connector ecosystem

## Contributing, security, and license

Contributions are welcome; read [CONTRIBUTING.md](CONTRIBUTING.md) and follow the [Code of Conduct](CODE_OF_CONDUCT.md). Report vulnerabilities through the process in [SECURITY.md](SECURITY.md), not a public issue.

APILoom is available under the [MIT License](LICENSE).
