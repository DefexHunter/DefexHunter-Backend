"""Project service layer."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.projects import repository
from app.modules.projects.schemas import (
    AnalyzeStartedResponse,
    ProjectPredictionResponse,
    ProjectRiskAssessmentResponse,
)
from services.auth.models.user import User
from services.project.models.file_metrics import ExtractionStatus
from services.project.service import project_service
from services.project.service.adapters import (
    PredictionInput,
    PredictionService,
    RiskInput,
    RiskService,
    StaticAnalysisService,
)

list_github_repos = project_service.list_github_repos
list_github_branches = project_service.list_github_branches
create_project = project_service.create_project
list_projects = project_service.list_projects
get_project = project_service.get_project
delete_project = project_service.delete_project


async def predict_project_defects(
    *,
    db: AsyncSession,
    current_user: User,
    project_id: uuid.UUID,
    prediction_service: PredictionService,
) -> ProjectPredictionResponse:
    await project_service.get_project(db, current_user, project_id)

    counts = await repository.get_status_counts(db, project_id)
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

    all_rows = await repository.get_by_project(db, project_id)
    completed_rows = [
        row
        for row in all_rows
        if row.status == ExtractionStatus.COMPLETED and row.metrics_json
    ]
    if not completed_rows:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Metrics extraction finished but no completed metric rows are available "
                "(all files may have failed). Cannot run prediction."
            ),
        )

    result = await prediction_service.predict_batch(
        project_id=str(project_id),
        files=[
            PredictionInput(file_path=row.file_path, metrics=row.metrics_json)
            for row in completed_rows
        ],
    )
    return ProjectPredictionResponse.model_validate(result)


async def start_project_analysis(
    *,
    db: AsyncSession,
    current_user: User,
    project_id: uuid.UUID,
    static_analysis_service: StaticAnalysisService,
    github_token: str | None,
) -> AnalyzeStartedResponse:
    project = await project_service.get_project(db, current_user, project_id)
    scan_id: str | None = None

    try:
        sca_result = await static_analysis_service.start_scan(
            repo_full_name=project.repo_full_name,
            github_token=github_token,
            enable_llm=True,
            branch=project.branch,
            commit_sha=project.last_commit_sha,
        )
        scan_id = sca_result.get("scan_id")
    except HTTPException:
        pass

    return AnalyzeStartedResponse(
        project_id=str(project_id),
        message="Metrics extraction and SCA scan started.",
        scan_id=scan_id,
    )


async def assess_project_risk(
    *,
    db: AsyncSession,
    current_user: User,
    project_id: uuid.UUID,
    risk_service: RiskService,
    prediction_service: PredictionService,
    static_analysis_service: StaticAnalysisService,
    scan_id: str | None = None,
) -> ProjectRiskAssessmentResponse:
    await project_service.get_project(db, current_user, project_id)

    counts = await repository.get_status_counts(db, project_id)
    if counts["total"] == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No metrics found. Run /analyze first and wait for extraction to complete.",
        )
    if counts["PENDING"] > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Metrics extraction still in progress "
                f"({counts['COMPLETED']}/{counts['total']} completed). Try again shortly."
            ),
        )

    all_rows = await repository.get_by_project(db, project_id)
    completed_rows = [
        row
        for row in all_rows
        if row.status == ExtractionStatus.COMPLETED and row.metrics_json
    ]
    if not completed_rows:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No completed metrics available. Cannot run prediction.",
        )

    ml_result = await prediction_service.predict_batch(
        project_id=str(project_id),
        files=[
            PredictionInput(file_path=row.file_path, metrics=row.metrics_json)
            for row in completed_rows
        ],
    )

    sca_per_file: dict[str, dict[str, float]] = {}
    if scan_id:
        try:
            sca_result = await static_analysis_service.get_scan_status(scan_id)
            sca_status = sca_result.get("status")
            risk_ready_statuses = {"risk_ready", "llm_enriching", "completed", "failed"}
            if sca_status and sca_status not in risk_ready_statuses:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"SCA scan is still in progress (status: {sca_status}). Please try again shortly.",
                )

            fuzzy_inputs = sca_result.get("fuzzy_inputs") or {}
            sca_per_file = fuzzy_inputs.get("per_file", {})
            if sca_status in {"risk_ready", "llm_enriching"} and not sca_per_file:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="SCA risk inputs are not ready yet. Please try again shortly.",
                )
        except HTTPException as exc:
            if exc.status_code == status.HTTP_409_CONFLICT:
                raise

    sca_normalised = {
        path.replace("\\", "/").lstrip("./").lower(): values
        for path, values in sca_per_file.items()
    }
    files = []
    for prediction in ml_result.get("predictions", []):
        norm_path = prediction["file_path"].replace("\\", "/").lstrip("./").lower()
        sca_entry = sca_normalised.get(norm_path, {})
        files.append(
            RiskInput(
                file_path=prediction["file_path"],
                defect_probability=prediction["defect_probability"],
                alert_severity=sca_entry.get(
                    "alert_severity",
                    sca_entry.get("severity_score", 0.0),
                ),
                security_severity=sca_entry.get(
                    "security_severity",
                    sca_entry.get("security_score", 0.0),
                ),
            )
        )

    result = await risk_service.assess(project_id=str(project_id), files=files)
    return ProjectRiskAssessmentResponse.model_validate(result)
