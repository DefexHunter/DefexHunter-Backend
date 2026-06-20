"""Project API routes."""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Header, HTTPException, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.modules.diagram_analysis.schemas import DiagramValidationResponse
from app.modules.diagram_analysis.api import _raise_validation_error
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.projects import service
from app.modules.projects.schemas import (
    AnalyzeStartedResponse,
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
    SectionStatusResponse,
    LatestCommitResponse,
)
from app.modules.dashboard.schemas import (
    DashboardProjectSummary,
    LatestProjectPredictionResult,
    LatestMlPredictionSummary,
)
from app.modules.scans.schemas import ScanStatusResponse, ScanCreatedResponse
from app.modules.textual_analysis.schemas import AnalysisReport

router = APIRouter()


def _section_status_response(
    project_id: uuid.UUID,
    module: str,
    step,
) -> SectionStatusResponse:
    display_status = {
        "not_started": "Not Started",
        "queued": "In Progress",
        "running": "In Progress",
        "ready": "Ready",
        "failed": "Failed",
        "stale": "Ready",
    }[step.status]
    return SectionStatusResponse(
        status=display_status,
        commit_sha=step.commit_sha,
        project_id=project_id,
        module=module,
        status_code=step.status,
        current_commit_sha=step.current_commit_sha,
        is_current_commit=step.is_current_commit,
        started_at=step.started_at,
        completed_at=step.completed_at,
        updated_at=step.updated_at,
        progress_percent=step.progress_percent,
        error_message=step.error_message,
        artifact_id=step.artifact_id,
        artifact_available=step.artifact_available,
    )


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
    "/{project_id}/metrics/extract",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Manually trigger metrics extraction",
)
async def trigger_extraction(
    project_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.trigger_metrics_extraction(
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
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.predict_project_defects(
        db=db,
        current_user=current_user,
        project_id=project_id,
        prediction_service=request.app.state.prediction_service,
    )


@router.post(
    "/{project_id}/requirements/analyze",
    response_model=AnalysisReport,
    summary="Analyze the current requirements document for a project",
)
async def analyze_project_requirements(
    project_id: uuid.UUID,
    file: UploadFile = File(
        ...,
        description="Requirements document (PDF, DOCX, XLSX, CSV)",
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    file_name = file.filename or "requirements"
    content = await file.read()
    return await service.analyze_project_requirements(
        db=db,
        current_user=current_user,
        project_id=project_id,
        file_name=file_name,
        content=content,
    )


@router.post(
    "/{project_id}/diagrams/validate",
    response_model=DiagramValidationResponse,
    responses={
        200: {"description": "Diagram validated successfully"},
        400: {"description": "Bad request - invalid format, type, or syntax error"},
        422: {"description": "Unprocessable entity - file type, encoding, or size issue"},
        500: {"description": "Internal server error"},
    },
    summary="Validate a diagram for a project",
)
async def validate_project_diagram(
    project_id: uuid.UUID,
    diagram_file: UploadFile = File(..., description="UTF-8 text file containing diagram content"),
    diagram_name: str | None = Form("diagram"),
    format: str | None = Form(None, description="Diagram format: 'plantuml', 'mermaid', or 'xmi'"),
    diagram_type: str | None = Form(
        None,
        description="Diagram type: 'class', 'sequence', 'activity', or 'usecase'",
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Validate a diagram for a project.
    
    This endpoint now returns proper HTTP status codes:
    - 200: Validation successful
    - 400: Invalid format/type or syntax errors
    - 422: File type, encoding, or size issues
    - 500: Unexpected system errors
    """
    result = await service.validate_project_diagram(
        db=db,
        current_user=current_user,
        project_id=project_id,
        file_name=diagram_file.filename,
        content=await diagram_file.read(),
        diagram_name=diagram_name,
        format=format,
        diagram_type=diagram_type,
    )
    
    # If validation failed, raise HTTPException with appropriate status code
    if not result.detection_successful:
        _raise_validation_error(result)
    
    # Success - return 200 with validation results
    return result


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
    return await service.analyze_project_with_background(
        db=db,
        current_user=current_user,
        project_id=project_id,
        background_tasks=background_tasks,
        static_analysis_service=request.app.state.static_analysis_service,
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
    "/{project_id}/status/metrics",
    response_model=SectionStatusResponse,
    summary="Get the status of metrics extraction",
)
async def get_metrics_status_section(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    summary = await service.get_project_workflow_status(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )
    return _section_status_response(project_id, "metrics", summary.workflow.steps["metrics"])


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
    "/{project_id}/ml/latest",
    response_model=LatestMlPredictionSummary,
    summary="Get latest saved ML prediction summary for a project",
)
async def get_project_latest_ml_prediction(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await service.get_latest_ml_prediction_summary(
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
    "/{project_id}/status/ml",
    response_model=SectionStatusResponse,
    summary="Get the status of ML predictions",
)
async def get_ml_status_section(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    summary = await service.get_project_workflow_status(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )
    return _section_status_response(project_id, "ml", summary.workflow.steps["ml"])


@router.get(
    "/{project_id}/status/sca",
    response_model=SectionStatusResponse,
    summary="Get the status of SCA analysis",
)
async def get_sca_status_section(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    summary = await service.get_project_workflow_status(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )
    return _section_status_response(project_id, "sca", summary.workflow.steps["sca"])


@router.get(
    "/{project_id}/status/analysis",
    response_model=SectionStatusResponse,
    summary="Get the status of the final risk assessment (Fuzzy Logic)",
)
async def get_analysis_status_section(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    summary = await service.get_project_workflow_status(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )
    return _section_status_response(project_id, "analysis", summary.workflow.steps["risk"])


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
    request: Request,
    scan_id: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.assess_project_risk(
        db=db,
        current_user=current_user,
        project_id=project_id,
        risk_service=request.app.state.risk_service,
        prediction_service=request.app.state.prediction_service,
        static_analysis_service=request.app.state.static_analysis_service,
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
