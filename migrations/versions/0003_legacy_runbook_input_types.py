"""Backfill input types for runbooks created before typed workflow inputs."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any
from uuid import uuid4

from alembic import op
import sqlalchemy as sa


revision = "0003_legacy_runbook_input_types"
down_revision = "0002_p0_hardening"
branch_labels = None
depends_on = None


def _type_from_default(default: Any) -> str:
    """Return the narrow type proved by a non-null JSON scalar default."""
    # bool is a subclass of int in Python, so this check must remain first.
    if isinstance(default, bool):
        return "boolean"
    if isinstance(default, int):
        return "integer"
    if isinstance(default, float):
        return "number"
    return "string"


def _migrate_plan(plan: Any) -> tuple[Any, bool]:
    """Copy and repair recognized inputs without changing any existing field."""
    if not isinstance(plan, Mapping):
        return plan, False
    inputs = plan.get("inputs")
    if not isinstance(inputs, list):
        return plan, False

    migrated_inputs: list[Any] = []
    changed = False
    for value in inputs:
        if isinstance(value, Mapping) and "type" not in value:
            migrated_input = dict(value)
            migrated_input["type"] = _type_from_default(value.get("default"))
            migrated_inputs.append(migrated_input)
            changed = True
        else:
            migrated_inputs.append(value)

    if not changed:
        return plan, False
    migrated_plan = deepcopy(dict(plan))
    migrated_plan["inputs"] = migrated_inputs
    return migrated_plan, True


def upgrade() -> None:
    bind = op.get_bind()
    runbooks = sa.table(
        "runbooks",
        sa.column("id", sa.Uuid()),
        sa.column("plan_json", sa.JSON()),
        sa.column("plan_revision", sa.String()),
    )
    rows = bind.execute(sa.select(runbooks.c.id, runbooks.c.plan_json)).mappings()
    for row in rows:
        migrated_plan, changed = _migrate_plan(row["plan_json"])
        if changed:
            bind.execute(
                sa.update(runbooks)
                .where(runbooks.c.id == row["id"])
                .values(plan_json=migrated_plan, plan_revision=str(uuid4()))
            )


def downgrade() -> None:
    # This compatibility repair is intentionally irreversible: removing a type
    # could corrupt plans created after the upgrade, and old revisions cannot be
    # reconstructed safely. A schema downgrade requires no action here.
    pass
