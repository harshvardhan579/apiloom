#!/usr/bin/env bash
set -Eeuo pipefail

readonly TEST_DATABASE_NAME="apiloom_test"
readonly TEST_DATABASE_URL="postgresql+asyncpg://apiloom_test:apiloom_test_only@127.0.0.1:55432/apiloom_test"

cleanup() {
  local exit_status=$?
  trap - EXIT INT TERM
  echo "Removing only the disposable db-test service..."
  docker compose --profile test rm --stop --force db-test >/dev/null 2>&1 || true
  exit "${exit_status}"
}

on_signal() {
  exit "$1"
}

trap cleanup EXIT
trap 'on_signal 130' INT
trap 'on_signal 143' TERM

if [[ ! -x ./.venv/bin/alembic || ! -x ./.venv/bin/pytest ]]; then
  echo "Missing .venv test tools; install requirements-dev.lock first." >&2
  exit 2
fi

echo "Starting disposable PostgreSQL service for database: ${TEST_DATABASE_NAME}"
docker compose --profile test up --detach --wait db-test

echo "Applying migrations to disposable database: ${TEST_DATABASE_NAME}"
DATABASE_URL="${TEST_DATABASE_URL}" ./.venv/bin/alembic upgrade head

echo "Running PostgreSQL integration test against database: ${TEST_DATABASE_NAME}"
APILOOM_TEST_POSTGRES_URL="${TEST_DATABASE_URL}" \
  ./.venv/bin/pytest tests/test_postgres_integration.py
