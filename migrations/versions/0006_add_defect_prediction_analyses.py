"""add_defect_prediction_analyses

Revision ID: 0006
Revises: 0005
Create Date: 2026-06-17 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0006"
down_revision: Union[str, Sequence[str], None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "defect_prediction_analyses",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id",
            UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("commit_sha", sa.String(64), nullable=False),
        sa.Column("total_files", sa.Integer(), nullable=False),
        sa.Column("defective_files", sa.Integer(), nullable=False),
        sa.Column("defect_ratio", sa.Float(), nullable=False),
        sa.Column("result_json", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_defect_prediction_analyses_project_id",
        "defect_prediction_analyses",
        ["project_id"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_defect_prediction_project_commit",
        "defect_prediction_analyses",
        ["project_id", "commit_sha"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_defect_prediction_project_commit",
        "defect_prediction_analyses",
        type_="unique",
    )
    op.drop_index(
        "ix_defect_prediction_analyses_project_id",
        table_name="defect_prediction_analyses",
    )
    op.drop_table("defect_prediction_analyses")
