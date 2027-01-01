"""Project API routes."""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.projects import service
from app.modules.projects.schemas import (
    ExtractionStatusRead,
    FileMetricsRead,
    GitHubBranchRead,
    GitHubRepoRead,
    ProjectCreate,
    ProjectPredictionResponse,
    ProjectRead,
    ProjectRiskAssessmentResponse,
    ProjectFileContentResponse,
    ProjectScanRunRequest,
    LatestCommitResponse,
)
from app.modules.dashboard.schemas import (
    DashboardProjectSummary,
    LatestProjectPredictionResult,
)
from app.modules.scans.schemas import ScanStatusResponse, ScanCreatedResponse

router = APIRouter()


@router.get(
    "/github/repos",
    response_model=list[GitHubRepoRead],
    summary="List GitHub repos accessible to the authenticated user",
)
async def list_repos(
    current_user: User = Depends(get_current_user),
):
    return await service.list_github_repos(current_user)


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
    return await service.list_github_branches(current_user, owner, repo)


@router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new project linked to a GitHub repo and branch",
)
async def create_project(
    data: ProjectCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_project_and_start_metrics(
        db=db,
        current_user=current_user,
        data=data,
        background_tasks=background_tasks,
    )


@router.get(
    "",
    response_model=list[ProjectRead],
    summary="List all projects for the current user",
)
async def list_projects(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_projects(db, current_user)


@router.get(
    "/{project_id}",
    response_model=ProjectRead,
    summary="Get a specific project by id",
)
async def get_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_project(db, current_user, project_id)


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
    await service.delete_project(db, current_user, project_id)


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
    return await service.get_project_metrics(db, current_user, project_id)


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
    return await service.get_metrics_status(db, current_user, project_id)


@router.post(
    "/{project_id}/metrics/run",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Extract a project's metrics again",
)
async def rerun_project_metrics(
    project_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    await service.rerun_project_metrics(
        db=db,
        current_user=current_user,
        project_id=project_id,
        background_tasks=background_tasks,
    )


@router.post(
    "/{project_id}/predict",
    response_model=ProjectPredictionResponse,
    summary="Run defect prediction for a project",
)
async def predict_defects(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.predict_project_defects(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )


@router.post(
    "/{project_id}/sca/run",
    response_model=ScanCreatedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run static code analysis for a project",
)
async def run_project_sca_scan(
    project_id: uuid.UUID,
    body: ProjectScanRunRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    x_github_token: str | None = Header(default=None, alias="X-GitHub-Token"),
):
    return await service.run_project_sca_scan(
        db=db,
        current_user=current_user,
        project_id=project_id,
        body=body,
        github_token=x_github_token,
    )


@router.get(
    "/{project_id}/sca/latest",
    response_model=ScanStatusResponse,
    summary="Get the latest SCA scan for a project",
)
async def get_latest_project_sca_scan(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    scan = await service.get_latest_project_scan(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )
    if scan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No SCA scans found for this project.",
        )
    return ScanStatusResponse.model_validate(scan)


@router.get(
    "/{project_id}/workflow-status",
    response_model=DashboardProjectSummary,
    summary="Get dashboard workflow status for one project",
)
async def get_project_workflow_status(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await service.get_project_workflow_status(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )


@router.get(
    "/{project_id}/predictions/latest",
    response_model=LatestProjectPredictionResult,
    summary="Get latest saved ML prediction rows for a project",
)
async def get_project_latest_prediction_results(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await service.get_latest_project_prediction_result(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )


@router.get(
    "/{project_id}/latest-commit",
    response_model=LatestCommitResponse,
    summary="Get the latest commit on the current project's branch",
)
async def get_project_latest_commit(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await service.get_latest_commit(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )



@router.post(
    "/{project_id}/risk-assess",
    response_model=ProjectRiskAssessmentResponse,
    summary="Run full risk assessment for a project",
)
async def assess_project_risk(
    project_id: uuid.UUID,
    scan_id: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.assess_project_risk(
        db=db,
        current_user=current_user,
        project_id=project_id,
        scan_id=scan_id,
    )


@router.get(
    "/{project_id}/risk-assess",
    response_model=ProjectRiskAssessmentResponse,
    summary="Get the saved FL risk assessment for a project",
)
async def get_project_risk_assessment(
    project_id: uuid.UUID,
    scan_id: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_project_risk_assessment(
        db=db,
        current_user=current_user,
        project_id=project_id,
        scan_id=scan_id,
    )


@router.get(
    "/{project_id}/files/{file_path:path}",
    response_model=ProjectFileContentResponse,
    summary="Get file contents for a project by path",
)
async def get_project_file(
    project_id: uuid.UUID,
    file_path: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_project_file_content(
        db=db,
        current_user=current_user,
        project_id=project_id,
        file_path=file_path,
    )
