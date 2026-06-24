"""add_scan_error_details

Revision ID: 0008
Revises: fdcaea5b5c43
Create Date: 2026-06-24 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0008"
down_revision: Union[str, Sequence[str], None] = "fdcaea5b5c43"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("scan_analyses", sa.Column("error_details", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("scan_analyses", "error_details")
