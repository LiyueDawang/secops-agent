"""运行 token/成本字段

Revision ID: 0006_usage
Revises: 0005_run_traces
Create Date: 2026-12-07
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0006_usage"
down_revision = "0005_run_traces"
branch_labels = None
depends_on = None

COLUMNS = (
    ("prompt_tokens", sa.Integer(), False, 0),
    ("completion_tokens", sa.Integer(), False, 0),
    ("total_tokens", sa.Integer(), False, 0),
    ("cost_usd", sa.Float(), False, 0.0),
)


def upgrade() -> None:
    for name, type_, nullable, default in COLUMNS:
        for table in ("runs", "run_steps"):
            op.add_column(
                table,
                sa.Column(name, type_, nullable=nullable, server_default=str(default)),
            )


def downgrade() -> None:
    for name, _type, _nullable, _default in reversed(COLUMNS):
        for table in ("runs", "run_steps"):
            op.drop_column(table, name)
