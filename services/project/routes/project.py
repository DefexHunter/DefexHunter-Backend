"""Project routes for CRUD, metrics, prediction, analysis, and risk flows."""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, get_db
from app.core.security import decrypt_github_token
from services.auth.models.user import User
from services.project.repository import metrics_repository
from services.project.schemas.metrics import ExtractionStatusRead, FileMetricsRead
from services.project.schemas.prediction import ProjectPredictionResponse
from services.project.schemas.project import (
    GitHubBranchRead,
    GitHubRepoRead,
    ProjectCreate,
    ProjectRead,
)
from services.project.schemas.risk import (
    AnalyzeStartedResponse,
    ProjectRiskAssessmentResponse,
)
from services.project.service import analysis, metrics_extractor, project_service

router = APIRouter()


@router.get(
    "/github/repos",
    response_model=list[GitHubRepoRead],
    summary="List GitHub repos accessible to the authenticated user",
)
async def list_repos(
    current_user: User = Depends(get_current_user),
):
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
    project = await project_service.get_project(db, current_user, project_id)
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
    return await analysis.predict_project_defects(
        db=db,
        current_user=current_user,
        project_id=project_id,
        prediction_service=request.app.state.prediction_port,
    )


@router.post(
    "/{project_id}/analyze",
    response_model=AnalyzeStartedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run metrics extraction and SCA scan for a project",
)
async def analyze_project(
    project_id: uuid.UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    project = await project_service.get_project(db, current_user, project_id)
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

    github_token: str | None = None
    if token_encrypted:
        try:
            github_token = decrypt_github_token(token_encrypted)
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Stored GitHub token is invalid. Please reconnect your GitHub account.",
            )

    return await analysis.start_project_analysis(
        db=db,
        current_user=current_user,
        project_id=project_id,
        static_analysis_service=request.app.state.static_analysis_port,
        github_token=github_token,
    )


@router.post(
    "/{project_id}/risk-assess",
    response_model=ProjectRiskAssessmentResponse,
    summary="Run full risk assessment: ML prediction + SCA scores fused via fuzzy logic",
)
async def assess_project_risk(
    project_id: uuid.UUID,
    request: Request,
    scan_id: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await analysis.assess_project_risk(
        db=db,
        current_user=current_user,
        project_id=project_id,
        risk_service=request.app.state.risk_port,
        prediction_service=request.app.state.prediction_port,
        static_analysis_service=request.app.state.static_analysis_port,
        scan_id=scan_id,
    )
