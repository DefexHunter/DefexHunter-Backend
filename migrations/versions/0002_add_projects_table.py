"""add projects table

Revision ID: 0002
Revises: 0001
Create Date: 2026-02-27 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'projects',
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('repo_full_name', sa.String(255), nullable=False, comment='owner/repo'),
        sa.Column('branch', sa.String(255), nullable=False),
        sa.Column('last_commit_sha', sa.String(40), nullable=False, comment='SHA-1 of the latest commit at creation time'),
        sa.Column('status', sa.Enum('ACTIVE', 'ARCHIVED', name='project_status'), nullable=False),
        sa.Column(
            'user_id',
            UUID(as_uuid=True),
            sa.ForeignKey('users.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_projects_user_id', 'projects', ['user_id'], unique=False)
    op.create_unique_constraint(
        'uq_project_user_repo_branch',
        'projects',
        ['user_id', 'repo_full_name', 'branch'],
    )


def downgrade() -> None:
    op.drop_constraint('uq_project_user_repo_branch', 'projects', type_='unique')
    op.drop_index('ix_projects_user_id', table_name='projects')
    op.drop_table('projects')
    op.execute("DROP TYPE IF EXISTS project_status")

