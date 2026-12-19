"""review tasks created_at for stable listing order

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "review_tasks",
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    # 存量回填：优先任务开始时间，其次结束时间
    op.execute(
        "UPDATE review_tasks SET created_at = "
        "COALESCE(started_at, ended_at) WHERE created_at IS NULL"
    )


def downgrade() -> None:
    op.drop_column("review_tasks", "created_at")
