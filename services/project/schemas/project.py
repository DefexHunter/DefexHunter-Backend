import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from services.project.models.project import ProjectStatus


# ── Request schemas ──────────────────────────────────────────────


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    repo_full_name: str = Field(
        ..., min_length=3, max_length=255,
        description="GitHub repo in owner/repo format",
        examples=["octocat/Hello-World"],
        pattern=r"^[^/]+/[^/]+$",
    )
    branch: str = Field(
        ..., min_length=1, max_length=255,
        description="Branch name to track",
        examples=["main"],
    )

    @field_validator("repo_full_name")
    @classmethod
    def validate_repo_full_name(cls, v: str) -> str:
        """Ensure the value is strictly 'owner/repo' with no empty parts."""
        parts = v.split("/")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            raise ValueError(
                "repo_full_name must be in 'owner/repo' format "
                "with non-empty owner and repo name."
            )
        return v


# ── Response schemas ─────────────────────────────────────────────


class ProjectRead(BaseModel):
    id: uuid.UUID
    name: str
    repo_full_name: str
    branch: str
    last_commit_sha: str
    status: ProjectStatus
    user_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class GitHubRepoRead(BaseModel):
    """Minimal repo info returned from GitHub."""
    id: int
    full_name: str
    private: bool
    default_branch: str
    description: str | None = None
    html_url: str


class GitHubBranchRead(BaseModel):
    """Minimal branch info returned from GitHub."""
    name: str
    commit_sha: str

