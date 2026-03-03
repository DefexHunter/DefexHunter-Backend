"""add file_metrics table

Revision ID: 0003
Revises: 0002
Create Date: 2026-03-01 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB, ENUM as PG_ENUM

revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        DO $$ BEGIN
            CREATE TYPE extraction_status AS ENUM ('PENDING', 'COMPLETED', 'FAILED');
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
        """
    )

    op.create_table(
        'file_metrics',
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            'project_id',
            UUID(as_uuid=True),
            sa.ForeignKey('projects.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column('file_path', sa.String(1024), nullable=False,
                  comment='Relative path from repo root'),
        sa.Column('commit_sha', sa.String(40), nullable=False,
                  comment='Commit SHA this extraction is based on'),
        sa.Column('metrics_json', JSONB, nullable=True,
                  comment='Aggregated file-level JM1 metrics dict'),
        sa.Column('function_metrics', JSONB, nullable=True,
                  comment='List of per-function JM1 metric dicts'),
        sa.Column(
            'status',
            PG_ENUM('PENDING', 'COMPLETED', 'FAILED', name='extraction_status',
                    create_type=False),
            nullable=False,
        ),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )

    op.create_index('ix_file_metrics_project_id', 'file_metrics', ['project_id'])
    op.create_unique_constraint(
        'uq_file_metrics_project_file_commit',
        'file_metrics',
        ['project_id', 'file_path', 'commit_sha'],
    )


def downgrade() -> None:
    op.drop_constraint('uq_file_metrics_project_file_commit', 'file_metrics', type_='unique')
    op.drop_index('ix_file_metrics_project_id', table_name='file_metrics')
    op.drop_table('file_metrics')
    op.execute("DROP TYPE IF EXISTS extraction_status")