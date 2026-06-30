"""Project service layer."""

import base64
import binascii
from app.db.session import SessionLocal
from app.modules.metrics.models import FileMetrics
from datetime import datetime, timezone
import logging
import uuid
from typing import Any
import asyncio
from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import ValidationError

from app.core.security import decrypt_github_token
from app.modules.auth.models import User
from app.modules.defect_prediction import service as prediction_service_module
from app.modules.defect_prediction.service import predict_batch
from app.modules.defect_prediction.predictor import PredictionUnavailableError
from app.modules.fuzzy_logic.schemas import FileRiskInput, RiskAssessmentRequest
from app.modules.fuzzy_logic import service as fuzzy_logic_service
from app.modules.textual_analysis import service as textual_analysis_service
from app.modules.diagram_analysis import service as diagram_analysis_service
from app.modules.fuzzy_logic.service import assess_project_risk_async as assess_fuzzy_logic_risk
from app.modules.dashboard import service as dashboard_service
from app.modules.auth import service as auth_service
from app.modules.scans import service as scans_service
from app.modules.scans.schemas import ScanRequest
from app.modules.metrics.models import ExtractionStatus
from app.modules.projects import repository
from app.modules.scans.models import ScanAnalysis

from app.modules.projects.models import Project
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
    ProjectFileContentResponse, LatestCommitResponse,
)
from app.modules.repositories import github_client
from app.modules.metrics import service as metrics_service

logger = logging.getLogger("app.modules.projects.service")


def _branch_sha(branch_data: Any) -> str:
    try:
        sha = branch_data["commit"]["sha"]
    except (KeyError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub returned invalid branch data.",
        ) from exc
    if not isinstance(sha, str) or not sha:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub returned invalid branch data.",
        )
    return sha


def _get_github_token(user: User) -> str:
    if not user.github_token_encrypted:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Connect your GitHub account first (GET /auth/github/connect).",
        )
    try:
        return decrypt_github_token(user.github_token_encrypted)
    except Exception as exc:
        logger.error(f"Failed to decrypt GitHub token for user {user.id}: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to decrypt the saved GitHub credentials. Please reconnect your GitHub account.",
        )


async def list_github_repos(user: User) -> list[GitHubRepoRead]:
    token = _get_github_token(user)
    raw = await github_client.list_repos(token)
    try:
        return [GitHubRepoRead.model_validate(item) for item in raw]
    except (TypeError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub returned invalid repository data.",
        ) from exc


async def list_github_branches(user: User, owner: str, repo: str) -> list[GitHubBranchRead]:
    token = _get_github_token(user)
    raw = await github_client.list_branches(token, owner, repo)
    try:
        return [
            GitHubBranchRead(name=item["name"], commit_sha=_branch_sha(item))
            for item in raw
        ]
    except (KeyError, TypeError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub returned invalid branch data.",
        ) from exc


async def create_project(
        db: AsyncSession,
        user: User,
        data: ProjectCreate,
) -> ProjectRead:
    token = _get_github_token(user)
    try:
        owner, repo = data.repo_full_name.split("/", 1)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="repo_full_name must be in 'owner/repo' format.",
        )

    branch_data = await github_client.get_branch(token, owner, repo, data.branch)
    last_commit_sha = _branch_sha(branch_data)

    project = Project(
        name=data.name,
        repo_full_name=data.repo_full_name,
        branch=data.branch,
        last_commit_sha=last_commit_sha,
        user_id=user.id,
    )

    try:
        project = await repository.create(db, project)
        db.add(
            FileMetrics(
                id=uuid.uuid4(),
                project_id=project.id,
                file_path="__placeholder__",
                commit_sha=last_commit_sha,
                metrics_json=None,
                function_metrics=None,
                status=ExtractionStatus.PENDING,
                created_at=datetime.now(timezone.utc),
            )
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A project with this repo and branch already exists.",
        )
    except Exception as exc:
        await db.rollback()
        logger.error(f"Database error during project creation: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create project due to a database error.",
        )

    return ProjectRead.model_validate(project)


async def create_project_and_start_metrics(
        *,
        db: AsyncSession,
        current_user: User,
        data: ProjectCreate,
        background_tasks: Any,
) -> ProjectRead:
    project = await create_project(db, current_user, data)
    _schedule_metrics_extraction(background_tasks, project, current_user.github_token_encrypted)
    return project


async def list_projects(db: AsyncSession, user: User) -> list[ProjectRead]:
    projects = await repository.list_by_user(db, user.id)
    return [ProjectRead.model_validate(project) for project in projects]


async def list_project_models(db: AsyncSession, user: User) -> list[Project]:
    return await repository.list_by_user(db, user.id)


async def get_project_model(
        db: AsyncSession,
        user: User,
        project_id: uuid.UUID,
) -> Project:
    project = await repository.get_by_id(db, project_id, user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return project


async def get_project(db: AsyncSession, user: User, project_id: uuid.UUID) -> ProjectRead:
    project = await get_project_model(db, user, project_id)
    return ProjectRead.model_validate(project)


async def delete_project(db: AsyncSession, user: User, project_id: uuid.UUID) -> None:
    project = await repository.get_by_id(db, project_id, user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    try:
        await repository.delete_project(db, project)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.error(f"Database error during project deletion for ID {project_id}: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete the project due to a database error.",
        )


async def get_project_metrics(
        db: AsyncSession,
        user: User,
        project_id: uuid.UUID,
) -> list[FileMetricsRead]:
    await get_project(db, user, project_id)
    rows = await repository.get_metrics_by_project(db, project_id)
    return [FileMetricsRead.model_validate(row) for row in rows]


async def get_project_metric_rows(
        db: AsyncSession,
        user: User,
        project_id: uuid.UUID,
) -> list:
    await get_project(db, user, project_id)
    return await repository.get_metrics_by_project(db, project_id)


async def get_project_metric_counts(
        db: AsyncSession,
        user: User,
        project_id: uuid.UUID,
) -> dict[str, int]:
    await get_project(db, user, project_id)
    return await repository.get_status_counts(db, project_id)


async def get_metrics_status(
        db: AsyncSession,
        user: User,
        project_id: uuid.UUID,
) -> ExtractionStatusRead:
    await get_project(db, user, project_id)
    counts = await repository.get_status_counts(db, project_id)
    return ExtractionStatusRead(
        project_id=project_id,
        total=counts["total"],
        completed=counts["COMPLETED"],
        failed=counts["FAILED"],
        pending=counts["PENDING"],
    )


async def clear_project_metrics(db: AsyncSession, project_id: uuid.UUID) -> None:
    await repository.delete_by_project(db, project_id)
    await db.commit()


def _schedule_metrics_extraction(
        background_tasks: Any,
        project: ProjectRead,
        token_encrypted: str | None,
) -> None:
    background_tasks.add_task(
        metrics_service.run_extraction,
        project.id,
        project.repo_full_name,
        project.branch,
        project.last_commit_sha,
        token_encrypted,
    )


async def trigger_metrics_extraction(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
        background_tasks: Any,
) -> dict[str, str]:
    project = await get_project(db, current_user, project_id)
    await clear_project_metrics(db, project_id)
    _schedule_metrics_extraction(background_tasks, project, current_user.github_token_encrypted)
    return {"message": "Metrics extraction started.", "project_id": str(project_id)}


async def analyze_project_requirements(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
        file_name: str,
        content: bytes,
):
    project = await get_project(db, current_user, project_id)
    return await textual_analysis_service.analyze_and_save_requirements_upload(
        db=db,
        project_id=project_id,
        commit_sha=project.last_commit_sha,
        file_name=file_name,
        content=content,
    )


async def validate_project_diagram(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
        file_name: str | None,
        content: bytes,
        diagram_name: str | None,
        format: str | None,
        diagram_type: str | None,
):
    project = await get_project(db, current_user, project_id)
    return await diagram_analysis_service.validate_and_save_diagram_upload(
        db=db,
        project_id=project_id,
        commit_sha=project.last_commit_sha,
        file_name=file_name,
        content=content,
        diagram_name=diagram_name,
        format=format,
        diagram_type=diagram_type,
    )


async def predict_project_defects(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
) -> ProjectPredictionResponse:
    project = await get_project(db, current_user, project_id)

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

    all_rows = await repository.get_metrics_by_project(db, project_id)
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

    try:
        result = (
            await predict_batch(
                project_id=str(project_id),
                files=[
                    {"file_path": row.file_path, "metrics": row.metrics_json}
                    for row in completed_rows
                ],
            )
        ).model_dump(mode="json")
        response = ProjectPredictionResponse.model_validate(result)
    except HTTPException:
        raise
    except PredictionUnavailableError as exc:
        logger.warning("Prediction unavailable for project %s: %s", project_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Defect prediction is temporarily unavailable.",
        ) from exc
    except Exception as exc:
        logger.error(f"Prediction service failure for project {project_id}: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Defect prediction failed due to an internal error.",
        ) from exc

    try:
        await prediction_service_module.upsert_for_project_commit(
            db,
            project_id=project_id,
            commit_sha=project.last_commit_sha,
            result_json=response.model_dump(mode="json"),
        )
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.error(f"Database error during prediction upsert for project {project_id}: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save prediction results due to a database error.",
        )
    return response


async def start_project_analysis(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
        github_token: str | None,
) -> AnalyzeStartedResponse:
    project = await get_project(db, current_user, project_id)
    scan_id: str | None = None

    sca_result = await scans_service.start_scan(
        db=db,
        body=ScanRequest(
            source=project.repo_full_name,
            source_type="github",
            enable_llm=True,
            branch=project.branch,
            commit_sha=project.last_commit_sha,
            project_id=project_id,
        ),
        github_token=github_token,
    )
    scan_id = str(sca_result.scan_id)

    return AnalyzeStartedResponse(
        project_id=str(project_id),
        message="Metrics extraction and SCA scan started.",
        scan_id=scan_id,
    )


async def analyze_project_with_background(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
        background_tasks: Any,
) -> AnalyzeStartedResponse:
    project = await get_project(db, current_user, project_id)
    await clear_project_metrics(db, project_id)
    _schedule_metrics_extraction(background_tasks, project, current_user.github_token_encrypted)

    github_token: str | None = None
    if current_user.github_token_encrypted:
        try:
            github_token = decrypt_github_token(current_user.github_token_encrypted)
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Stored GitHub token is invalid. Please reconnect your GitHub account.",
            )

    return await start_project_analysis(
        db=db,
        current_user=current_user,
        project_id=project_id,
        github_token=github_token,
    )


async def run_project_sca_scan(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
        body,
        github_token: str | None,
):
    project = await get_project(db, current_user, project_id)
    resolved_github_token = github_token or auth_service.get_optional_github_token(current_user)
    return await scans_service.start_scan(
        db=db,
        body=ScanRequest(
            source=project.repo_full_name,
            source_type="github",
            language=body.language,
            enable_llm=body.enable_llm,
            llm_workers=body.llm_workers,
            branch=project.branch,
            commit_sha=project.last_commit_sha,
            project_id=project_id,
        ),
        github_token=resolved_github_token,
    )


async def get_latest_project_scan(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
) -> ScanAnalysis | None:
    await get_project(db, current_user, project_id)
    return await scans_service.get_latest_scan_by_project(db, project_id)


async def assess_project_risk(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
        scan_id: str | None = None,
) -> ProjectRiskAssessmentResponse:
    project = await repository.get_by_id(db, project_id, current_user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    cached_analysis = await fuzzy_logic_service.get_for_project_snapshot(
        db,
        project_id=project_id,
        commit_sha=project.last_commit_sha,
        scan_id=scan_id,
    )
    if cached_analysis and cached_analysis.result_json.get("status") != "failed":
        return ProjectRiskAssessmentResponse.model_validate(
            cached_analysis.result_json
        )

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

    all_rows = await repository.get_metrics_by_project(db, project_id)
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

    try:
        ml_result = (
            await predict_batch(
                project_id=str(project_id),
                files=[
                    {"file_path": row.file_path, "metrics": row.metrics_json}
                    for row in completed_rows
                ],
            )
        ).model_dump(mode="json")
    except HTTPException:
        raise
    except PredictionUnavailableError as exc:
        logger.warning("Prediction unavailable for project %s: %s", project_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Defect prediction is temporarily unavailable.",
        ) from exc
    except Exception as exc:
        logger.error(f"Prediction service failure during risk assessment for project {project_id}: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Defect prediction failed due to an internal error.",
        ) from exc

    try:
        await prediction_service_module.upsert_for_project_commit(
            db,
            project_id=project_id,
            commit_sha=project.last_commit_sha,
            result_json=ml_result,
        )

        sca_per_file: dict[str, dict[str, float]] = {}
        if scan_id:
            try:
                try:
                    parsed_scan_id = uuid.UUID(scan_id)
                except ValueError as exc:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Invalid scan ID.",
                    ) from exc
                scan = await scans_service.get_scan(db=db, scan_id=parsed_scan_id)
                if scan is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Scan not found",
                    )

                sca_status = scan.status
                risk_ready_statuses = {"risk_ready", "completed", "failed"}
                if sca_status and sca_status not in risk_ready_statuses:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"SCA scan is still in progress (status: {sca_status}). Please try again shortly.",
                    )

                fuzzy_inputs = scan.fuzzy_inputs or {}
                sca_per_file = fuzzy_inputs.get("per_file", {})
                if sca_status in {"risk_ready", "llm_enriching"} and not sca_per_file:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="SCA risk inputs are not ready yet. Please try again shortly.",
                    )
            except HTTPException as exc:
                if exc.status_code == status.HTTP_409_CONFLICT:
                    raise
                elif exc.status_code == status.HTTP_404_NOT_FOUND:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"SCA scan with ID '{scan_id}' not found.",
                    )
                elif exc.status_code in {status.HTTP_502_BAD_GATEWAY, status.HTTP_503_SERVICE_UNAVAILABLE}:
                    logger.warning(
                        f"SCA service returned {exc.status_code} for scan ID {scan_id}. "
                        "Proceeding in degraded mode without static analysis data.",
                        exc_info=True
                    )
                else:
                    raise
            except Exception as exc:
                logger.error(f"Failed to fetch SCA scan status for scan ID {scan_id}: {exc}", exc_info=True)
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to fetch SCA scan details.",
                ) from exc

        sca_normalised = {
            path.replace("\\", "/").lstrip("./").lower(): values
            for path, values in sca_per_file.items()
        }
        files = []
        for prediction in ml_result.get("predictions", []):
            norm_path = prediction["file_path"].replace("\\", "/").lstrip("./").lower()
            sca_entry = sca_normalised.get(norm_path, {})
            files.append(
                FileRiskInput(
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

        try:
            result = await assess_fuzzy_logic_risk(
                RiskAssessmentRequest(project_id=str(project_id), files=files)
            )
            response = ProjectRiskAssessmentResponse.model_validate(
                result.model_dump(mode="json")
            )
        except HTTPException:
            raise
        except Exception as exc:
            logger.error(f"Fuzzy logic risk service failure for project {project_id}: {exc}", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Risk assessment failed due to an internal error.",
            ) from exc

        await fuzzy_logic_service.upsert_for_project_snapshot(
            db,
            project_id=project_id,
            commit_sha=project.last_commit_sha,
            scan_id=scan_id,
            file_count=len(response.file_results),
            result_json=response.model_dump(mode="json"),
        )
        await db.commit()
        return response

    except HTTPException:
        await db.rollback()
        raise
    except Exception as exc:
        await db.rollback()
        logger.error(f"Failed to complete risk assessment for project {project_id}: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to run risk assessment due to an internal error.",
        )


async def get_project_risk_assessment(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
        scan_id: str | None = None,
) -> ProjectRiskAssessmentResponse:
    project = await repository.get_by_id(db, project_id, current_user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    cached_analysis = await fuzzy_logic_service.get_latest_for_project(
        db,
        project_id=project_id,
        commit_sha=project.last_commit_sha,
        scan_id=scan_id,
    )
    if not cached_analysis:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No saved FL analysis found for this project commit.",
        )
    if cached_analysis.result_json.get("status") == "failed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The latest risk assessment failed. Retry the project analysis.",
        )

    return ProjectRiskAssessmentResponse.model_validate(cached_analysis.result_json)


async def get_project_workflow_status(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
):
    return await dashboard_service.get_project_workflow_status(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )


async def get_latest_ml_prediction_summary(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
):
    return await dashboard_service.get_latest_ml_prediction_summary(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )


async def get_latest_project_prediction_result(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
):
    return await dashboard_service.get_latest_project_prediction_result(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )


async def _persist_pipeline_failure(
        project_id: uuid.UUID,
        commit_sha: str,
        scan_id: uuid.UUID | None,
) -> None:
    try:
        async with SessionLocal() as db:
            await fuzzy_logic_service.upsert_for_project_snapshot(
                db,
                project_id=project_id,
                commit_sha=commit_sha,
                scan_id=str(scan_id) if scan_id else None,
                file_count=0,
                result_json={
                    "status": "failed",
                    "error_message": "Automatic project analysis failed.",
                },
            )
            await db.commit()
    except Exception:
        logger.exception("Could not persist pipeline failure for project %s", project_id)


async def _run_full_analysis_pipeline_on_new_commit(
        current_user: User,
        project_id: uuid.UUID,
        new_sha: str,
) -> None:
    logger.info(f"Starting automatic concurrent analysis pipeline for project {project_id} at commit {new_sha}")
    scan_id: uuid.UUID | None = None

    async def run_metrics_and_prediction() -> None:
        token_encrypted = current_user.github_token_encrypted
        async with SessionLocal() as db:
            project = await get_project_model(db, current_user, project_id)
            repo_full_name = project.repo_full_name
            branch = project.branch

            # Clear old metrics first and write a pending placeholder via repository
            await repository.delete_by_project(db, project_id)
            await repository.bulk_upsert(
                db,
                [
                    FileMetrics(
                        id=uuid.uuid4(),
                        project_id=project_id,
                        file_path="__placeholder__",
                        commit_sha=new_sha,
                        metrics_json=None,
                        function_metrics=None,
                        status=ExtractionStatus.PENDING,
                        created_at=datetime.now(timezone.utc),
                    )
                ],
            )
            await db.commit()

        # Run metrics extraction
        await metrics_service.run_extraction(
            project_id=project_id,
            repo_full_name=repo_full_name,
            branch=branch,
            commit_sha=new_sha,
            github_token_encrypted=token_encrypted,
        )
        logger.info(f"Metrics extraction completed for project {project_id}")

        # Defect Prediction (runs immediately after metrics extraction)
        async with SessionLocal() as db:
            await predict_project_defects(
                db=db,
                current_user=current_user,
                project_id=project_id,
            )
            logger.info(f"Defect prediction completed for project {project_id}")

    async def run_sca_scan() -> uuid.UUID:
        nonlocal scan_id
        async with SessionLocal() as db:
            project = await get_project_model(db, current_user, project_id)
            repo_full_name = project.repo_full_name
            branch = project.branch

            latest_scan = await scans_service.get_latest_scan_by_project(db, project_id)
            language = latest_scan.language if latest_scan else None
            enable_llm = latest_scan.enable_llm if latest_scan else True

            token = _get_github_token(current_user)

            scan_response = await scans_service.start_scan(
                db=db,
                body=ScanRequest(
                    source=repo_full_name,
                    source_type="github",
                    language=language,
                    enable_llm=enable_llm,
                    branch=branch,
                    commit_sha=new_sha,
                    project_id=project_id,
                ),
                github_token=token,
            )
            scan_id = scan_response.scan_id
            logger.info(f"SCA scan started with ID {scan_id} for project {project_id}")

        # Wait for the SCA scan task to complete directly
        await scans_service.wait_for_scan(scan_id)
        return scan_id

    try:
        # Run Metrics/Prediction and SCA in parallel
        results = await asyncio.gather(
            run_metrics_and_prediction(),
            run_sca_scan(),
            return_exceptions=False,
        )
        scan_id = results[1]

        # 3. Risk Assessment (runs after both Metrics/Prediction and SCA are done)
        async with SessionLocal() as db:
            await assess_project_risk(
                db=db,
                current_user=current_user,
                project_id=project_id,
                scan_id=str(scan_id),
            )
            logger.info(f"Fuzzy logic risk assessment completed successfully for project {project_id}")

    except Exception as exc:
        logger.error(f"Failed to run automatic full analysis pipeline for project {project_id}: {exc}", exc_info=True)
        await _persist_pipeline_failure(project_id, new_sha, scan_id)


async def get_latest_commit(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
) -> LatestCommitResponse:
    project = await get_project_model(db, current_user, project_id)
    token = _get_github_token(current_user)
    owner, repo = project.repo_full_name.split("/", 1)
    branch_data = await github_client.get_branch(token, owner, repo, project.branch)
    new_sha = _branch_sha(branch_data)

    if project.last_commit_sha != new_sha:
        project.last_commit_sha = new_sha
        try:
            await db.commit()
            await db.refresh(project)
        except Exception:
            await db.rollback()
            raise

        # Trigger the full analysis pipeline after the tracked commit is current.
        asyncio.create_task(
            _run_full_analysis_pipeline_on_new_commit(
                current_user=current_user,
                project_id=project_id,
                new_sha=new_sha,
            )
        )

    return LatestCommitResponse(commit_sha=new_sha)


async def get_project_file_content(
        *,
        db: AsyncSession,
        current_user: User,
        project_id: uuid.UUID,
        file_path: str,
) -> ProjectFileContentResponse:
    project = await get_project(db, current_user, project_id)
    token = _get_github_token(current_user)
    owner, repo = project.repo_full_name.split("/", 1)
    ref = project.last_commit_sha or project.branch

    payload = await github_client.get_file_content(token, owner, repo, file_path, ref)
    if isinstance(payload, list):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Requested path is a directory, not a file.",
        )
    if payload.get("type") != "file":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Requested path is not a file.",
        )

    encoding = payload.get("encoding")
    content_base64 = payload.get("content")
    content_text: str | None = None
    is_binary = False
    if content_base64 and encoding == "base64":
        try:
            raw = base64.b64decode("".join(content_base64.split()), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="GitHub returned invalid file content.",
            ) from exc
        try:
            content_text = raw.decode("utf-8")
        except UnicodeDecodeError:
            is_binary = True
    else:
        content_text = None

    return ProjectFileContentResponse(
        project_id=project.id,
        repo_full_name=project.repo_full_name,
        path=payload.get("path") or file_path,
        ref=ref,
        commit_sha=project.last_commit_sha,
        branch=project.branch,
        sha=payload.get("sha"),
        size=payload.get("size"),
        encoding=encoding,
        content=content_text,
        content_base64=content_base64 if is_binary else None,
        is_binary=is_binary,
    )
