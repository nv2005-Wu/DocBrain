"""pipeline_runs 执行租约：防止僵尸任务与活跃任务并发双写

Revision ID: 3f1a9c2d7e04
Revises: 7c4e2f91a8b3
Create Date: 2026-12-03 21:40:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3f1a9c2d7e04"
down_revision: str | None = "7c4e2f91a8b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("pipeline_runs", sa.Column("lease_owner", sa.String(length=128), nullable=True))
    op.add_column("pipeline_runs", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_pipeline_runs_lease_owner", "pipeline_runs", ["lease_owner"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_pipeline_runs_lease_owner", table_name="pipeline_runs")
    op.drop_column("pipeline_runs", "lease_expires_at")
    op.drop_column("pipeline_runs", "lease_owner")
