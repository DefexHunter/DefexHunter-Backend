"""cascade_scan_analyses_on_project_delete

Revision ID: 0005
Revises: 0004
Create Date: 2026-06-16 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0005"
down_revision: Union[str, Sequence[str], None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        DELETE FROM scan_analyses
        WHERE project_id NOT IN (SELECT id FROM projects)
        """
    )
    op.create_index(
        "ix_scan_analyses_project_id",
        "scan_analyses",
        ["project_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_scan_analyses_project_id_projects",
        "scan_analyses",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_scan_analyses_project_id_projects",
        "scan_analyses",
        type_="foreignkey",
    )
    op.drop_index("ix_scan_analyses_project_id", table_name="scan_analyses")
