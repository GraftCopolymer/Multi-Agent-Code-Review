"""team rule documents and per-project version pointer

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rule_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("source_kind", sa.String(length=16), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("content_md", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_rule_documents_project_id", "rule_documents", ["project_id"])
    op.create_index("ix_rule_documents_version", "rule_documents", ["version"])
    op.create_table(
        "project_rules_pointer",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("active_version", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("project_id"),
    )


def downgrade() -> None:
    op.drop_table("project_rules_pointer")
    op.drop_index("ix_rule_documents_version", table_name="rule_documents")
    op.drop_index("ix_rule_documents_project_id", table_name="rule_documents")
    op.drop_table("rule_documents")
