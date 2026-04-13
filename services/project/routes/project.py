"""Project routes — CRUD + GitHub repo/branch listing.

All endpoints require a valid Bearer access token.
"""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, get_current_user
from services.auth.models.user import User
from services.project.schemas.project import (
    GitHubBranchRead,
    GitHubRepoRead,
    ProjectCreate,
    ProjectRead,
)
from services.project.schemas.insights import (
    ActivityFeed,
    CommitActivity,
    IssuePrStats,
    LanguageDistribution,
    RepositoryInsights,
    RepositorySummary,
    TopContributors,
)
from services.project.schemas.metrics import ExtractionStatusRead, FileMetricsRead
from services.project.service import project_service
from services.project.service import metrics_extractor
from services.project.repository import metrics_repository

router = APIRouter()


# ──────────────────── GitHub helpers ─────────────────────────────


@router.get(
    "/github/repos",
    response_model=list[GitHubRepoRead],
    summary="List GitHub repos accessible to the authenticated user",
)
async def list_repos(
    current_user: User = Depends(get_current_user),
):
    """Uses the user's stored (encrypted) GitHub token to list repos."""
    return await project_service.list_github_repos(current_user)


@router.get(
    "/github/repos/{owner}/{repo}/branches",
    response_model=list[GitHubBranchRead],
    summary="List branches for a GitHub repo",
)
async def list_branches(
    owner: str,
    repo: str,
    current_user: User = Depends(get_current_user),
):
    return await project_service.list_github_branches(current_user, owner, repo)


# ──────────────────── Project CRUD ───────────────────────────────


@router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new project linked to a GitHub repo + branch",
)
async def create_project(
    data: ProjectCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Validates the repo/branch via GitHub API, fetches the latest commit SHA,
    then creates the project record and triggers background metrics extraction."""
    project = await project_service.create_project(db, current_user, data)

    background_tasks.add_task(
        metrics_extractor.run_extraction,
        project.id,
        project.repo_full_name,
        project.branch,
        project.last_commit_sha,
        current_user.github_token_encrypted,
    )

    return project


@router.get(
    "",
    response_model=list[ProjectRead],
    summary="List all projects for the current user",
)
async def list_projects(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await project_service.list_projects(db, current_user)


@router.get(
    "/{project_id}",
    response_model=ProjectRead,
    summary="Get a specific project by ID",
)
async def get_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await project_service.get_project(db, current_user, project_id)


@router.get(
    "/{project_id}/insights",
    response_model=RepositoryInsights,
    summary="Get full repository insights dashboard data",
)
async def get_repository_insights(
    project_id: uuid.UUID,
    days: int = 30,
    contributor_limit: int = 3,
    feed_limit: int = 3,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await project_service.get_project_insights(
        db,
        current_user,
        project_id,
        days=max(1, min(days, 90)),
        contributor_limit=max(1, min(contributor_limit, 10)),
        feed_limit=max(1, min(feed_limit, 10)),
    )


@router.get(
    "/{project_id}/insights/summary",
    response_model=RepositorySummary,
    summary="Get repository summary card metrics",
)
async def get_repository_summary(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(db, current_user, project_id)
    return insights.summary


@router.get(
    "/{project_id}/insights/languages",
    response_model=LanguageDistribution,
    summary="Get repository language distribution",
)
async def get_repository_languages(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(db, current_user, project_id)
    return insights.languages


@router.get(
    "/{project_id}/insights/activity",
    response_model=CommitActivity,
    summary="Get repository commit activity",
)
async def get_repository_activity(
    project_id: uuid.UUID,
    days: int = 30,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(
        db,
        current_user,
        project_id,
        days=max(1, min(days, 90)),
    )
    return insights.activity


@router.get(
    "/{project_id}/insights/contributors",
    response_model=TopContributors,
    summary="Get top contributors",
)
async def get_repository_contributors(
    project_id: uuid.UUID,
    limit: int = 3,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(
        db,
        current_user,
        project_id,
        contributor_limit=max(1, min(limit, 10)),
    )
    return insights.top_contributors


@router.get(
    "/{project_id}/insights/issues-prs",
    response_model=IssuePrStats,
    summary="Get open issues and pull-request stats",
)
async def get_repository_issue_pr_stats(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(db, current_user, project_id)
    return insights.issues_prs


@router.get(
    "/{project_id}/insights/feed",
    response_model=ActivityFeed,
    summary="Get last repository activity events",
)
async def get_repository_feed(
    project_id: uuid.UUID,
    limit: int = 3,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    insights = await project_service.get_project_insights(
        db,
        current_user,
        project_id,
        feed_limit=max(1, min(limit, 10)),
    )
    return insights.feed


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project",
)
async def delete_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await project_service.delete_project(db, current_user, project_id)


# ──────────────────── Metrics endpoints ──────────────────────────


@router.get(
    "/{project_id}/metrics",
    response_model=list[FileMetricsRead],
    summary="Get per-file JM1 metrics for a project",
)
async def get_project_metrics(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Returns stored file-level JM1 metrics. Empty list if extraction hasn't completed."""
    await project_service.get_project(db, current_user, project_id)
    return await metrics_repository.get_by_project(db, project_id)


@router.get(
    "/{project_id}/metrics/status",
    response_model=ExtractionStatusRead,
    summary="Get metrics extraction status for a project",
)
async def get_metrics_status(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Returns total/completed/failed/pending counts for the extraction."""
    await project_service.get_project(db, current_user, project_id)
    counts = await metrics_repository.get_status_counts(db, project_id)
    return ExtractionStatusRead(
        project_id=project_id,
        total=counts["total"],
        completed=counts["COMPLETED"],
        failed=counts["FAILED"],
        pending=counts["PENDING"],
    )


@router.post(
    "/{project_id}/metrics/extract",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Manually trigger (re-)extraction of JM1 metrics",
)
async def trigger_extraction(
    project_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Deletes existing metrics rows and re-runs extraction in the background."""
    project = await project_service.get_project(db, current_user, project_id)

    await metrics_repository.delete_by_project(db, project_id)
    await db.commit()

    background_tasks.add_task(
        metrics_extractor.run_extraction,
        project.id,
        project.repo_full_name,
        project.branch,
        project.last_commit_sha,
        current_user.github_token_encrypted,
    )

    return {"message": "Metrics extraction started.", "project_id": str(project_id)}
