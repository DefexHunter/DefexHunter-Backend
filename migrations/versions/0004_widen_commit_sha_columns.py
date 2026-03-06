"""widen commit sha columns from 40 to 64 chars

GitHub is migrating from SHA-1 (40 hex chars) to SHA-256 (64 hex chars).
This migration widens last_commit_sha on projects and commit_sha on
file_metrics from VARCHAR(40) to VARCHAR(64) so both column types can
accommodate either hash format without truncation.

Revision ID: 0004
Revises: 0003
Create Date: 2026-03-04 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0004'
down_revision: Union[str, Sequence[str], None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Widen projects.last_commit_sha
    op.alter_column(
        'projects',
        'last_commit_sha',
        existing_type=sa.String(40),
        type_=sa.String(64),
        existing_nullable=False,
        comment='SHA of the latest commit at creation time (SHA-1=40, SHA-256=64 chars)',
    )

    # Widen file_metrics.commit_sha
    op.alter_column(
        'file_metrics',
        'commit_sha',
        existing_type=sa.String(40),
        type_=sa.String(64),
        existing_nullable=False,
        comment='Commit SHA this extraction is based on (SHA-1=40, SHA-256=64 chars)',
    )


def downgrade() -> None:
    # Note: narrowing will fail if any existing value is longer than 40 chars.
    op.alter_column(
        'file_metrics',
        'commit_sha',
        existing_type=sa.String(64),
        type_=sa.String(40),
        existing_nullable=False,
    )

    op.alter_column(
        'projects',
        'last_commit_sha',
        existing_type=sa.String(64),
        type_=sa.String(40),
        existing_nullable=False,
    )

