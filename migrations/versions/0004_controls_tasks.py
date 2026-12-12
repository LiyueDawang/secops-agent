"""控制项目录与整改任务

Revision ID: 0004_controls_tasks
Revises: 0003_users
Create Date: 2026-12-07
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_controls_tasks"
down_revision = "0003_users"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "controls",
        sa.Column("control_id", sa.String(length=32), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("requirement", sa.Text(), nullable=True),
        sa.Column("level", sa.String(length=16), nullable=True),
        sa.Column("source", sa.String(length=128), nullable=True),
        sa.PrimaryKeyConstraint("control_id"),
    )

    op.create_table(
        "remediation_tasks",
        sa.Column("task_id", sa.String(length=32), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("finding_key", sa.String(length=64), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("due_date", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("task_id"),
    )
    op.create_index("ix_remediation_tasks_tenant_id", "remediation_tasks", ["tenant_id"])
    op.create_index("ix_remediation_tasks_finding_key", "remediation_tasks", ["finding_key"])
    op.create_index("ix_remediation_tasks_status", "remediation_tasks", ["status"])

    op.add_column(
        "findings", sa.Column("control_id", sa.String(length=32), nullable=True)
    )
    op.create_index("ix_findings_control_id", "findings", ["control_id"])


def downgrade() -> None:
    op.drop_index("ix_findings_control_id", table_name="findings")
    op.drop_column("findings", "control_id")
    op.drop_index("ix_remediation_tasks_status", table_name="remediation_tasks")
    op.drop_index("ix_remediation_tasks_finding_key", table_name="remediation_tasks")
    op.drop_index("ix_remediation_tasks_tenant_id", table_name="remediation_tasks")
    op.drop_table("remediation_tasks")
    op.drop_table("controls")
