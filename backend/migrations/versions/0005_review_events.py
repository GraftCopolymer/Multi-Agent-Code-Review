"""review events and task input snapshot

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "review_tasks",
        sa.Column("input_json", sa.JSON(), nullable=True),
    )
    op.create_table(
        "review_events",
        sa.Column("seq", sa.INTEGER(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("event", sa.String(length=32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("seq"),
    )
    op.create_index("ix_review_events_task_id", "review_events", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_review_events_task_id", table_name="review_events")
    op.drop_table("review_events")
    op.drop_column("review_tasks", "input_json")
