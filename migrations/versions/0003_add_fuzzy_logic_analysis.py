"""add_fuzzy_logic_analysis

Revision ID: 0003
Revises: 0002
Create Date: 2026-05-28 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "fuzzy_logic_analysis",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id",
            UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "commit_sha",
            sa.String(64),
            nullable=False,
            comment="Project commit SHA this FL result was calculated from",
        ),
        sa.Column(
            "scan_id",
            sa.String(64),
            nullable=True,
            comment="SCA scan UUID used for enrichment, if any",
        ),
        sa.Column(
            "scan_cache_key",
            sa.String(64),
            nullable=False,
            comment="Stable key for scan_id, including no-scan assessments",
        ),
        sa.Column("file_count", sa.Integer(), nullable=False),
        sa.Column(
            "result_json",
            JSONB,
            nullable=False,
            comment="Serialized ProjectRiskAssessmentResponse",
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_fuzzy_logic_analysis_project_id",
        "fuzzy_logic_analysis",
        ["project_id"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_fuzzy_logic_analysis_project_commit_scan",
        "fuzzy_logic_analysis",
        ["project_id", "commit_sha", "scan_cache_key"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_fuzzy_logic_analysis_project_commit_scan",
        "fuzzy_logic_analysis",
        type_="unique",
    )
    op.drop_index(
        "ix_fuzzy_logic_analysis_project_id",
        table_name="fuzzy_logic_analysis",
    )
    op.drop_table("fuzzy_logic_analysis")
