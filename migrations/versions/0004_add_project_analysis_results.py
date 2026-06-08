"""add_project_analysis_results

Revision ID: 0004
Revises: dcb6014d174d
Create Date: 2026-06-07 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "dcb6014d174d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "requirement_analyses",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id",
            UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("commit_sha", sa.String(64), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("result_json", JSONB, nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_requirement_analyses_project_id", "requirement_analyses", ["project_id"])
    op.create_index("ix_requirement_analyses_commit_sha", "requirement_analyses", ["commit_sha"])
    op.create_index("ix_requirement_analyses_is_active", "requirement_analyses", ["is_active"])

    op.create_table(
        "diagram_analyses",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id",
            UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("commit_sha", sa.String(64), nullable=False),
        sa.Column("diagram_name", sa.String(255), nullable=False),
        sa.Column("artifact_key", sa.String(255), nullable=False),
        sa.Column("diagram_type", sa.String(32), nullable=True),
        sa.Column("format", sa.String(32), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("result_json", JSONB, nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_diagram_analyses_project_id", "diagram_analyses", ["project_id"])
    op.create_index("ix_diagram_analyses_commit_sha", "diagram_analyses", ["commit_sha"])
    op.create_index("ix_diagram_analyses_artifact_key", "diagram_analyses", ["artifact_key"])
    op.create_index("ix_diagram_analyses_is_active", "diagram_analyses", ["is_active"])


def downgrade() -> None:
    op.drop_index("ix_diagram_analyses_is_active", table_name="diagram_analyses")
    op.drop_index("ix_diagram_analyses_artifact_key", table_name="diagram_analyses")
    op.drop_index("ix_diagram_analyses_commit_sha", table_name="diagram_analyses")
    op.drop_index("ix_diagram_analyses_project_id", table_name="diagram_analyses")
    op.drop_table("diagram_analyses")

    op.drop_index("ix_requirement_analyses_is_active", table_name="requirement_analyses")
    op.drop_index("ix_requirement_analyses_commit_sha", table_name="requirement_analyses")
    op.drop_index("ix_requirement_analyses_project_id", table_name="requirement_analyses")
    op.drop_table("requirement_analyses")
