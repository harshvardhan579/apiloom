"""P0 lifecycle, immutable preview binding, retry, and connection-version fields."""

from alembic import op
import sqlalchemy as sa


revision = "0002_p0_hardening"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for value in ("CANCELLING", "CANCELLED", "INTERRUPTED", "UNKNOWN_OUTCOME"):
                op.execute(f"ALTER TYPE workflowstatus ADD VALUE IF NOT EXISTS '{value}'")
    with op.batch_alter_table("workflows") as batch:
        batch.add_column(sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("cancellation_requested_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_index("ix_workflows_last_heartbeat_at", ["last_heartbeat_at"])
    with op.batch_alter_table("runbooks") as batch:
        batch.add_column(sa.Column("plan_revision", sa.String(), nullable=False, server_default="legacy"))
        batch.create_index("ix_runbooks_plan_revision", ["plan_revision"])
    with op.batch_alter_table("connections") as batch:
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    with op.batch_alter_table("runbook_executions") as batch:
        batch.add_column(sa.Column("input_digest", sa.String(), nullable=False, server_default=""))
        batch.add_column(sa.Column("plan_revision", sa.String(), nullable=False, server_default="legacy"))
        batch.add_column(sa.Column("connection_versions", sa.JSON(), nullable=False, server_default="{}"))
    with op.batch_alter_table("execution_steps") as batch:
        batch.add_column(sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("outcome", sa.String(), nullable=True))
        batch.add_column(sa.Column("retry_policy", sa.JSON(), nullable=False, server_default="{}"))
        batch.create_index("ix_execution_steps_outcome", ["outcome"])
        batch.create_unique_constraint("uq_execution_step_order", ["workflow_id", "step_order"])
    op.create_table(
        "plan_preview_grants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("runbook_id", sa.Uuid(), sa.ForeignKey("runbooks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_revision", sa.String(), nullable=False),
        sa.Column("input_digest", sa.String(), nullable=False),
        sa.Column("connection_versions", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_plan_preview_grants_runbook_id", "plan_preview_grants", ["runbook_id"])
    op.create_index("ix_plan_preview_grants_plan_revision", "plan_preview_grants", ["plan_revision"])
    op.create_index("ix_plan_preview_grants_created_at", "plan_preview_grants", ["created_at"])
    op.create_index("ix_plan_preview_grants_expires_at", "plan_preview_grants", ["expires_at"])


def downgrade() -> None:
    op.drop_table("plan_preview_grants")
    with op.batch_alter_table("execution_steps") as batch:
        batch.drop_constraint("uq_execution_step_order", type_="unique")
        batch.drop_index("ix_execution_steps_outcome")
        batch.drop_column("retry_policy")
        batch.drop_column("outcome")
        batch.drop_column("attempt_count")
    with op.batch_alter_table("runbook_executions") as batch:
        batch.drop_column("connection_versions")
        batch.drop_column("plan_revision")
        batch.drop_column("input_digest")
    with op.batch_alter_table("connections") as batch:
        batch.drop_column("version")
    with op.batch_alter_table("runbooks") as batch:
        batch.drop_index("ix_runbooks_plan_revision")
        batch.drop_column("plan_revision")
    with op.batch_alter_table("workflows") as batch:
        batch.drop_index("ix_workflows_last_heartbeat_at")
        batch.drop_column("cancellation_requested_at")
        batch.drop_column("last_heartbeat_at")
