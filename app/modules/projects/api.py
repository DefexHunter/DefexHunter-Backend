"""Project API routes."""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Header, HTTPException, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.core.security import decrypt_github_token
from app.modules.diagram_analysis import repository as diagram_analysis_repository
from app.modules.diagram_analysis.api import (
    DiagramValidationResponse,
    validate_diagram,
)
from app.modules.metrics import extractor as metrics_extractor
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.projects import repository, service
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
from app.modules.dashboard import service as dashboard_service
from app.modules.scans.schemas import ScanStatusResponse, ScanCreatedResponse, ScanRequest
from app.modules.scans import service as scans_service
from app.modules.textual_analysis import repository as requirements_repository
from app.modules.textual_analysis.schemas import AnalysisReport
from app.modules.textual_analysis.service import analyze_requirements_upload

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
    token_encrypted = current_user.github_token_encrypted
    project = await service.create_project(db, current_user, data)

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
    await service.get_project(db, current_user, project_id)
    return await repository.get_metrics_by_project(db, project_id)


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
    await service.get_project(db, current_user, project_id)
    counts = await repository.get_status_counts(db, project_id)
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
    summary="Manually trigger metrics extraction",
)
async def trigger_extraction(
    project_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    project = await service.get_project(db, current_user, project_id)
    token_encrypted = current_user.github_token_encrypted

    await repository.delete_by_project(db, project_id)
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
    summary="Analyze and save the current requirements document for a project",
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
    project = await service.get_project(db, current_user, project_id)
    file_name = file.filename or "requirements"
    content = await file.read()

    try:
        result = await analyze_requirements_upload(
            file_name=file_name,
            content=content,
        )
    except Exception as exc:
        await requirements_repository.save_failed(
            db,
            project_id=project_id,
            commit_sha=project.last_commit_sha,
            file_name=file_name,
            error_message=str(getattr(exc, "detail", exc)),
        )
        await db.commit()
        raise

    await requirements_repository.save_success(
        db,
        project_id=project_id,
        commit_sha=project.last_commit_sha,
        file_name=file_name,
        result_json=result.model_dump(mode="json"),
    )
    await db.commit()
    return result


@router.post(
    "/{project_id}/diagrams/validate",
    response_model=DiagramValidationResponse,
    summary="Validate and save a diagram analysis for a project",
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
    project = await service.get_project(db, current_user, project_id)
    response = await validate_diagram(
        diagram_file=diagram_file,
        diagram_name=diagram_name,
        format=format,
        diagram_type=diagram_type,
    )
    saved_name = response.diagram_name or diagram_name or diagram_file.filename or "diagram"

    if response.detection_successful:
        await diagram_analysis_repository.save_success(
            db,
            project_id=project_id,
            commit_sha=project.last_commit_sha,
            diagram_name=saved_name,
            diagram_type=response.detected_type,
            format=response.detected_format,
            result_json=response.model_dump(mode="json"),
        )
    else:
        await diagram_analysis_repository.save_failed(
            db,
            project_id=project_id,
            commit_sha=project.last_commit_sha,
            diagram_name=saved_name,
            diagram_type=response.detected_type,
            format=response.detected_format,
            error_message=response.error or "Diagram validation failed.",
        )
    await db.commit()
    return response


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
    project = await service.get_project(db, current_user, project_id)
    token_encrypted = current_user.github_token_encrypted

    await repository.delete_by_project(db, project_id)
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

    return await service.start_project_analysis(
        db=db,
        current_user=current_user,
        project_id=project_id,
        static_analysis_service=request.app.state.static_analysis_service,
        github_token=github_token,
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
    project = await service.get_project(db, current_user, project_id)
    
    # Map to the scans service ScanRequest
    scan_req = ScanRequest(
        source=project.repo_full_name,
        source_type="github",
        language=body.language,
        enable_llm=body.enable_llm,
        llm_workers=body.llm_workers,
        branch=project.branch,
        commit_sha=project.last_commit_sha,
        project_id=project_id,
    )

    # Get github token
    github_token = x_github_token
    if not github_token:
        from app.modules.auth.dependencies import inject_user_github_token
        headers = dict(request.headers)
        await inject_user_github_token(headers)
        github_token = headers.get("x-github-token")

    return await scans_service.start_scan(
        db=db,
        body=scan_req,
        github_token=github_token,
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
    summary = await dashboard_service.get_project_workflow_status(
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
    return await dashboard_service.get_project_workflow_status(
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
    return await dashboard_service.get_latest_ml_prediction_summary(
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
    return await dashboard_service.get_latest_project_prediction_result(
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
    summary = await dashboard_service.get_project_workflow_status(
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
    summary = await dashboard_service.get_project_workflow_status(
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
    summary = await dashboard_service.get_project_workflow_status(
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
    project = await service.get_project(db, current_user, project_id)
    token = service._get_github_token(current_user)
    owner, repo = project.repo_full_name.split("/", 1)
    
    branch_data = await service.github_client.get_branch(token, owner, repo, project.branch)
    return LatestCommitResponse(commit_sha=branch_data["commit"]["sha"])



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
