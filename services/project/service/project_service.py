"""Project service — business logic for project CRUD and GitHub integration."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decrypt_github_token
from services.auth.models.user import User
from services.project.models.project import Project
from services.project.repository import project_repository
from services.project.schemas.project import (
    GitHubBranchRead,
    GitHubRepoRead,
    ProjectCreate,
    ProjectRead,
)
from services.project.service import github_client


# ── Helpers ──────────────────────────────────────────────────────


def _get_github_token(user: User) -> str:
    """Decrypt and return the user's GitHub token, or raise 403."""
    if not user.github_token_encrypted:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Connect your GitHub account first (POST /auth/github).",
        )
    return decrypt_github_token(user.github_token_encrypted)


# ── GitHub read helpers ──────────────────────────────────────────


async def list_github_repos(user: User) -> list[GitHubRepoRead]:
    """List GitHub repos accessible to the user."""
    token = _get_github_token(user)
    raw = await github_client.list_repos(token)
    return [
        GitHubRepoRead(
            id=r["id"],
            full_name=r["full_name"],
            private=r["private"],
            default_branch=r["default_branch"],
            description=r.get("description"),
            html_url=r["html_url"],
        )
        for r in raw
    ]


async def list_github_branches(
    user: User, owner: str, repo: str,
) -> list[GitHubBranchRead]:
    """List branches for a given repo."""
    token = _get_github_token(user)
    raw = await github_client.list_branches(token, owner, repo)
    return [
        GitHubBranchRead(name=b["name"], commit_sha=b["commit"]["sha"])
        for b in raw
    ]


# ── Project CRUD ─────────────────────────────────────────────────


async def create_project(
    db: AsyncSession, user: User, data: ProjectCreate,
) -> ProjectRead:
    """Create a new project after validating the repo/branch via GitHub API."""
    token = _get_github_token(user)

    # Parse owner/repo from full_name
    parts = data.repo_full_name.split("/", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="repo_full_name must be in 'owner/repo' format.",
        )
    owner, repo = parts

    # Fetch the branch — validates both repo access and branch existence,
    # and gives us the latest commit SHA.
    branch_data = await github_client.get_branch(token, owner, repo, data.branch)
    last_commit_sha: str = branch_data["commit"]["sha"]

    project = Project(
        name=data.name,
        repo_full_name=data.repo_full_name,
        branch=data.branch,
        last_commit_sha=last_commit_sha,
        user_id=user.id,
    )

    try:
        project = await project_repository.create(db, project)
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A project with this repo and branch already exists.",
        )

    return ProjectRead.model_validate(project)


async def list_projects(db: AsyncSession, user: User) -> list[ProjectRead]:
    """Return all projects belonging to the user."""
    projects = await project_repository.list_by_user(db, user.id)
    return [ProjectRead.model_validate(p) for p in projects]


async def get_project(
    db: AsyncSession, user: User, project_id: uuid.UUID,
) -> ProjectRead:
    """Return a single project or 404."""
    project = await project_repository.get_by_id(db, project_id, user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return ProjectRead.model_validate(project)


async def delete_project(
    db: AsyncSession, user: User, project_id: uuid.UUID,
) -> None:
    """Delete a project or 404."""
    project = await project_repository.get_by_id(db, project_id, user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    await project_repository.delete_project(db, project)
    await db.commit()

