"""持久化案件队列

Revision ID: 0007_case_queue
Revises: 0006_usage
Create Date: 2026-12-07
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0007_case_queue"
down_revision = "0006_usage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "case_queue",
        sa.Column("job_id", sa.String(length=32), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("case_id", sa.String(length=128), nullable=False),
        sa.Column("alert", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("started_at", sa.String(length=40), nullable=True),
        sa.Column("finished_at", sa.String(length=40), nullable=True),
        sa.Column("worker", sa.String(length=64), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("job_id"),
        sa.UniqueConstraint("case_id"),
    )
    op.create_index("ix_case_queue_tenant_id", "case_queue", ["tenant_id"])
    op.create_index("ix_case_queue_status", "case_queue", ["status"])


def downgrade() -> None:
    op.drop_index("ix_case_queue_status", table_name="case_queue")
    op.drop_index("ix_case_queue_tenant_id", table_name="case_queue")
    op.drop_table("case_queue")
