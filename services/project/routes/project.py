"""Project routes — CRUD + GitHub repo/branch listing.

All endpoints require a valid Bearer access token.
"""

import uuid

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_db, get_current_user
from services.auth.models.user import User
from services.project.models.file_metrics import ExtractionStatus
from services.project.schemas.project import (
    GitHubBranchRead,
    GitHubRepoRead,
    ProjectCreate,
    ProjectRead,
)
from services.project.schemas.metrics import ExtractionStatusRead, FileMetricsRead
from services.project.schemas.prediction import ProjectPredictionResponse
from services.project.service import project_service
from services.project.service import metrics_extractor
from services.project.service import ml_client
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

    # Capture the encrypted token BEFORE create_project() calls db.commit().
    # SQLAlchemy's default expire_on_commit=True expires all ORM attributes
    # after commit, making lazy reloads unreliable for background tasks.
    token_encrypted = current_user.github_token_encrypted

    project = await project_service.create_project(db, current_user, data)

    background_tasks.add_task(
        metrics_extractor.run_extraction,
        project.id,
        project.repo_full_name,
        project.branch,
        project.last_commit_sha,
        token_encrypted,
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

    # Capture token before commit expires ORM attributes.
    token_encrypted = current_user.github_token_encrypted

    await metrics_repository.delete_by_project(db, project_id)
    await db.commit()

    background_tasks.add_task(
        metrics_extractor.run_extraction,
        project.id,
        project.repo_full_name,
        project.branch,
        project.last_commit_sha,
        token_encrypted,
    )

    return {"message": "Metrics extraction started.", "project_id": str(project_id)}


# ──────────────────── ML prediction endpoint ─────────────────────


@router.post(
    "/{project_id}/predict",
    response_model=ProjectPredictionResponse,
    summary="Run defect prediction for a project using the ML service",
)
async def predict_defects(
    project_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch this project's completed JM1 metrics from the DB and forward them
    to the ML service to get per-file defect probabilities.

    Returns 409 if metrics extraction is still in progress, or 404 if no
    metrics have been stored yet (project may still be initialising).
    """
    await project_service.get_project(db, current_user, project_id)

    counts = await metrics_repository.get_status_counts(db, project_id)

    if counts["total"] == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "No metrics found for this project. "
                "Metrics are extracted automatically when a project is created; "
                "please wait a moment and try again."
            ),
        )

    if counts["PENDING"] > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Metrics extraction is still in progress "
                f"({counts['COMPLETED']}/{counts['total']} files completed). "
                "Please try again shortly."
            ),
        )

    all_rows = await metrics_repository.get_by_project(db, project_id)
    completed_rows = [
        r for r in all_rows if r.status == ExtractionStatus.COMPLETED and r.metrics_json
    ]

    if not completed_rows:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Metrics extraction finished but no completed metric rows are available "
                "(all files may have failed). Cannot run prediction."
            ),
        )

    files = [
        {"file_path": row.file_path, "metrics": row.metrics_json}
        for row in completed_rows
    ]

    http_client: httpx.AsyncClient | None = getattr(request.app.state, "http_client", None)
    if http_client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="HTTP client is not initialized; prediction service is temporarily unavailable.",
        )

    return await ml_client.predict(
        client=http_client,
        ml_base_url=settings.ML_SERVICE_URL,
        api_prefix=settings.API_V1_STR,
        project_id=project_id,
        files=files,
    )
