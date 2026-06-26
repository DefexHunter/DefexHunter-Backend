"""harden_github_oauth

Revision ID: 0009
Revises: 0008
Create Date: 2026-06-26 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0009"
down_revision: Union[str, Sequence[str], None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "oauth_exchange_codes",
        sa.Column("result_nonce_hash", sa.String(length=64), nullable=True),
    )
    op.create_table(
        "oauth_consumed_states",
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("state_hash"),
    )


def downgrade() -> None:
    op.drop_table("oauth_consumed_states")
    op.drop_column("oauth_exchange_codes", "result_nonce_hash")
