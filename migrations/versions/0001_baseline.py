"""Baseline schema before P0 release hardening."""

from alembic import op
import sqlalchemy as sa


revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    workflow_status = sa.Enum("PENDING", "RUNNING", "COMPLETED", "FAILED", name="workflowstatus")
    audit_level = sa.Enum("INFO", "WARN", "ERROR", name="auditlevel")
    auth_type = sa.Enum("BEARER", "API_KEY", name="connectionauthtype")
    op.create_table(
        "workflows",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_prompt", sa.String(), nullable=False),
        sa.Column("status", workflow_status, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_workflows_status", "workflows", ["status"])
    op.create_table(
        "runbooks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=False),
        sa.Column("source_prompt", sa.String(), nullable=False),
        sa.Column("plan_json", sa.JSON(), nullable=False),
        sa.Column("is_favorite", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_runbooks_name", "runbooks", ["name"])
    op.create_index("ix_runbooks_is_favorite", "runbooks", ["is_favorite"])
    op.create_index("ix_runbooks_created_at", "runbooks", ["created_at"])
    op.create_table(
        "connections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("allowed_origin", sa.String(), nullable=False),
        sa.Column("auth_type", auth_type, nullable=False),
        sa.Column("header_name", sa.String(), nullable=True),
        sa.Column("encrypted_secret", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_connections_name", "connections", ["name"])
    op.create_index("ix_connections_allowed_origin", "connections", ["allowed_origin"])
    op.create_index("ix_connections_auth_type", "connections", ["auth_type"])
    op.create_index("ix_connections_created_at", "connections", ["created_at"])
    op.create_table(
        "execution_steps",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workflow_id",
            sa.Uuid(),
            sa.ForeignKey("workflows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("headers", sa.JSON(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column("output_data", sa.JSON(), nullable=False),
    )
    op.create_index("ix_execution_steps_workflow_id", "execution_steps", ["workflow_id"])
    op.create_index("ix_execution_steps_step_order", "execution_steps", ["step_order"])
    op.create_table(
        "workflow_results",
        sa.Column(
            "workflow_id",
            sa.Uuid(),
            sa.ForeignKey("workflows.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("output_data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workflow_id",
            sa.Uuid(),
            sa.ForeignKey("workflows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "step_id",
            sa.Uuid(),
            sa.ForeignKey("execution_steps.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("level", audit_level, nullable=False),
        sa.Column("message", sa.String(), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_logs_workflow_id", "audit_logs", ["workflow_id"])
    op.create_index("ix_audit_logs_step_id", "audit_logs", ["step_id"])
    op.create_index("ix_audit_logs_level", "audit_logs", ["level"])
    op.create_index("ix_audit_logs_timestamp", "audit_logs", ["timestamp"])
    op.create_table(
        "runbook_executions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "runbook_id",
            sa.Uuid(),
            sa.ForeignKey("runbooks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workflow_id",
            sa.Uuid(),
            sa.ForeignKey("workflows.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("input_values", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_runbook_executions_runbook_id", "runbook_executions", ["runbook_id"])
    op.create_index("ix_runbook_executions_workflow_id", "runbook_executions", ["workflow_id"])
    op.create_index("ix_runbook_executions_created_at", "runbook_executions", ["created_at"])
    op.create_table(
        "runbook_connection_bindings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "runbook_id",
            sa.Uuid(),
            sa.ForeignKey("runbooks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "connection_id",
            sa.Uuid(),
            sa.ForeignKey("connections.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("runbook_id", "connection_id", name="uq_runbook_connection_binding"),
    )
    op.create_index(
        "ix_runbook_connection_bindings_runbook_id", "runbook_connection_bindings", ["runbook_id"]
    )
    op.create_index(
        "ix_runbook_connection_bindings_connection_id",
        "runbook_connection_bindings",
        ["connection_id"],
    )
    op.create_index(
        "ix_runbook_connection_bindings_created_at", "runbook_connection_bindings", ["created_at"]
    )
    op.create_table(
        "assertion_results",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workflow_id",
            sa.Uuid(),
            sa.ForeignKey("workflows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "step_id",
            sa.Uuid(),
            sa.ForeignKey("execution_steps.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("assertion_order", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("operator", sa.String(), nullable=False),
        sa.Column("expected", sa.JSON(), nullable=True),
        sa.Column("actual", sa.JSON(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("message", sa.String(), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("step_id", "assertion_order", name="uq_step_assertion_order"),
    )
    op.create_index("ix_assertion_results_workflow_id", "assertion_results", ["workflow_id"])
    op.create_index("ix_assertion_results_step_id", "assertion_results", ["step_id"])
    op.create_index("ix_assertion_results_passed", "assertion_results", ["passed"])
    op.create_index("ix_assertion_results_timestamp", "assertion_results", ["timestamp"])


def downgrade() -> None:
    for table in (
        "assertion_results",
        "runbook_connection_bindings",
        "runbook_executions",
        "audit_logs",
        "workflow_results",
        "execution_steps",
        "connections",
        "runbooks",
        "workflows",
    ):
        op.drop_table(table)
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TYPE IF EXISTS auditlevel")
        op.execute("DROP TYPE IF EXISTS connectionauthtype")
        op.execute("DROP TYPE IF EXISTS workflowstatus")
