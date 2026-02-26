"""hash_refresh_token_column

Shrink the refresh_tokens.token column from String(512) to String(64)
now that we store a SHA-256 hex digest instead of the raw JWT.

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-02-26 13:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Truncate any existing rows first (raw JWTs are now invalid anyway
    # because the lookup key format changed to SHA-256 hashes).
    op.execute("DELETE FROM refresh_tokens")

    op.alter_column(
        'refresh_tokens',
        'token',
        existing_type=sa.String(512),
        type_=sa.String(64),
        nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        'refresh_tokens',
        'token',
        existing_type=sa.String(64),
        type_=sa.String(512),
        nullable=False,
    )

