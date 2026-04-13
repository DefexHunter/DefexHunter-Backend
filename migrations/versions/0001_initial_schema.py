"""initial_schema

Single baseline migration containing the full current schema.

Revision ID: 0001
Revises:
Create Date: 2026-03-04 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB

revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # users
    op.create_table(
        "users",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("password_hash", sa.String(128), nullable=True),
        sa.Column("github_id", sa.Integer(), nullable=True),
        sa.Column("github_token_encrypted", sa.Text(), nullable=True),
        sa.Column("profile_picture_url", sa.Text(), nullable=True),
        sa.Column("role", sa.Enum("USER", "ADMIN", name="user_role"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_username", "users", ["username"], unique=True)
    op.create_index("ix_users_github_id", "users", ["github_id"], unique=True)

    # email_verifications
    op.create_table(
        "email_verifications",
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("otp_hash", sa.String(length=64), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=True),
        sa.Column("last_name", sa.String(length=100), nullable=True),
        sa.Column("password_hash", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("email"),
    )

    # refresh_tokens
    op.create_table(
        "refresh_tokens",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("token", sa.String(64), nullable=False),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_refresh_tokens_token", "refresh_tokens", ["token"], unique=True)
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"], unique=False)

    # projects
    op.create_table(
        "projects",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("repo_full_name", sa.String(255), nullable=False, comment="owner/repo"),
        sa.Column("branch", sa.String(255), nullable=False),
        sa.Column(
            "last_commit_sha",
            sa.String(64),
            nullable=False,
            comment="SHA of the latest commit at creation time (SHA-1=40, SHA-256=64 chars)",
        ),
        sa.Column("status", sa.Enum("ACTIVE", "ARCHIVED", name="project_status"), nullable=False),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_projects_user_id", "projects", ["user_id"], unique=False)
    op.create_unique_constraint(
        "uq_project_user_repo_branch",
        "projects",
        ["user_id", "repo_full_name", "branch"],
    )

    # file_metrics
    op.create_table(
        "file_metrics",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "project_id",
            UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("file_path", sa.String(1024), nullable=False, comment="Relative path from repo root"),
        sa.Column(
            "commit_sha",
            sa.String(64),
            nullable=False,
            comment="Commit SHA this extraction is based on (SHA-1=40, SHA-256=64 chars)",
        ),
        sa.Column("metrics_json", JSONB, nullable=True, comment="Aggregated file-level JM1 metrics dict"),
        sa.Column("function_metrics", JSONB, nullable=True, comment="List of per-function JM1 metric dicts"),
        sa.Column("status", sa.Enum("PENDING", "COMPLETED", "FAILED", name="extraction_status"), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_file_metrics_project_id", "file_metrics", ["project_id"], unique=False)
    op.create_unique_constraint(
        "uq_file_metrics_project_file_commit",
        "file_metrics",
        ["project_id", "file_path", "commit_sha"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_file_metrics_project_file_commit", "file_metrics", type_="unique")
    op.drop_index("ix_file_metrics_project_id", table_name="file_metrics")
    op.drop_table("file_metrics")

    op.drop_constraint("uq_project_user_repo_branch", "projects", type_="unique")
    op.drop_index("ix_projects_user_id", table_name="projects")
    op.drop_table("projects")

    op.drop_index("ix_refresh_tokens_user_id", table_name="refresh_tokens")
    op.drop_index("ix_refresh_tokens_token", table_name="refresh_tokens")
    op.drop_table("refresh_tokens")

    op.drop_table("email_verifications")

    op.drop_index("ix_users_github_id", table_name="users")
    op.drop_index("ix_users_username", table_name="users")
    op.drop_table("users")

    op.execute("DROP TYPE IF EXISTS extraction_status")
    op.execute("DROP TYPE IF EXISTS project_status")
    op.execute("DROP TYPE IF EXISTS user_role")
