"""Dashboard workflow aggregation service."""

import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import User
from app.modules.defect_prediction import service as prediction_service
from app.modules.defect_prediction.models import DefectPredictionAnalysis
from app.modules.fuzzy_logic import service as fuzzy_service
from app.modules.fuzzy_logic.models import FuzzyLogicAnalysis
from app.modules.metrics.models import ExtractionStatus, FileMetrics
from app.modules.projects import service as project_service
from app.modules.projects.models import Project
from app.modules.projects.progress import running_step, step_failure
from app.modules.scans import service as scan_service
from app.modules.scans.models import ScanAnalysis
from app.modules.dashboard.schemas import (
    DashboardAnalysisSummary,
    DashboardArtifacts,
    DashboardProjectInfo,
    DashboardProjectSummary,
    DashboardProjectsResponse,
    DashboardStepStatus,
    DashboardWorkflow,
    LatestProjectPredictionResult,
    LatestMlPredictionSummary,
)

READY_SCAN_STATUSES = {"risk_ready", "completed"}
RUNNING_SCAN_STATUSES = {
    "fetching",
    "detecting",
    "db_resolving",
    "db_creating",
    "analyzing",
    "parsing",
    "risk_ready",
    "llm_enriching",
}
# The report is derived from the other steps, so it does not count as progress.
PROGRESS_STEPS = ("repository", "metrics", "ml", "sca", "risk")
WORKFLOW_ORDER = ("repository", "metrics", "ml", "sca", "risk", "report")
NEXT_STEP_LABELS = {
    "repository": "Connect repository",
    "metrics": "Run metrics extraction",
    "ml": "Run defect prediction",
    "sca": "Run static analysis",
    "risk": "Run risk assessment",
    "report": "Download report",
}


async def list_dashboard_projects(
    *,
    db: AsyncSession,
    current_user: User,
) -> DashboardProjectsResponse:
    projects = await project_service.list_project_models(db, current_user)
    summaries = [
        await build_project_summary(db=db, current_user=current_user, project=project)
        for project in projects
    ]
    summaries.sort(
        key=lambda item: item.project.last_activity_at or item.project.updated_at,
        reverse=True,
    )
    return DashboardProjectsResponse(
        generated_at=datetime.now(timezone.utc),
        projects=summaries,
    )


async def get_project_workflow_status(
    *,
    db: AsyncSession,
    current_user: User,
    project_id: uuid.UUID,
) -> DashboardProjectSummary:
    project = await project_service.get_project_model(db, current_user, project_id)
    return await build_project_summary(db=db, current_user=current_user, project=project)


async def get_latest_ml_prediction_summary(
    *,
    db: AsyncSession,
    current_user: User,
    project_id: uuid.UUID,
) -> LatestMlPredictionSummary:
    project = await project_service.get_project_model(db, current_user, project_id)

    analysis = await prediction_service.get_latest_for_project(
        db,
        project_id=project.id,
    )
    if analysis is None:
        return LatestMlPredictionSummary(
            project_id=str(project.id),
            current_commit_sha=project.last_commit_sha,
            status="not_started",
        )

    is_current = analysis.commit_sha == project.last_commit_sha
    return LatestMlPredictionSummary(
        project_id=str(project.id),
        commit_sha=analysis.commit_sha,
        current_commit_sha=project.last_commit_sha,
        is_current_commit=is_current,
        status="ready" if is_current else "stale",
        total_files=analysis.total_files,
        defective_files=analysis.defective_files,
        defect_ratio=analysis.defect_ratio,
        generated_at=analysis.updated_at,
        predictions_available=bool((analysis.result_json or {}).get("predictions")),
    )


async def get_latest_project_prediction_result(
    *,
    db: AsyncSession,
    current_user: User,
    project_id: uuid.UUID,
) -> LatestProjectPredictionResult:
    project = await project_service.get_project_model(db, current_user, project_id)

    analysis = await prediction_service.get_latest_for_project(
        db,
        project_id=project.id,
    )
    if analysis is None:
        return LatestProjectPredictionResult(
            project_id=str(project.id),
            current_commit_sha=project.last_commit_sha,
            status="not_started",
            summary={
                "total_files": 0,
                "defective_files": 0,
                "clean_files": 0,
                "defect_ratio": 0.0,
            },
        )

    result_json = analysis.result_json or {}
    predictions = result_json.get("predictions") or []
    is_current = analysis.commit_sha == project.last_commit_sha
    return LatestProjectPredictionResult(
        project_id=str(project.id),
        commit_sha=analysis.commit_sha,
        current_commit_sha=project.last_commit_sha,
        is_current_commit=is_current,
        status="ready" if is_current else "stale",
        generated_at=analysis.updated_at,
        model_info=None,
        predictions=predictions,
        summary={
            "total_files": analysis.total_files,
            "defective_files": analysis.defective_files,
            "clean_files": max(analysis.total_files - analysis.defective_files, 0),
            "defect_ratio": analysis.defect_ratio,
        },
    )


async def build_project_summary(
    *,
    db: AsyncSession,
    current_user: User,
    project: Project,
) -> DashboardProjectSummary:
    metrics_rows = await project_service.get_project_metric_rows(db, current_user, project.id)
    prediction = await prediction_service.get_latest_for_project(db, project_id=project.id)
    latest_scan = await scan_service.get_latest_scan_by_project(db, project.id)
    current_scan = await scan_service.get_latest_scan_by_project_statuses(
        db,
        project.id,
        READY_SCAN_STATUSES,
        commit_sha=project.last_commit_sha,
    )
    report_scan = current_scan or latest_scan
    fuzzy = await fuzzy_service.get_latest_for_project(
        db,
        project_id=project.id,
        commit_sha=project.last_commit_sha,
        scan_id=str(report_scan.id) if report_scan else None,
    )
    if fuzzy is None:
        fuzzy = await fuzzy_service.get_latest_any_for_project(
            db,
            project_id=project.id,
        )

    current_commit = project.last_commit_sha
    metrics_step = _metrics_step(project, metrics_rows)
    prediction_step = _prediction_step(project, prediction)
    sca_step = _sca_step(project, latest_scan)
    risk_step = _risk_step(project, fuzzy, report_scan)
    report_step = _report_step(project, prediction_step, sca_step, risk_step, fuzzy)

    steps = {
        "repository": _repository_step(project),
        "metrics": metrics_step,
        "ml": prediction_step,
        "sca": sca_step,
        "risk": risk_step,
        "report": report_step,
    }
    workflow = _workflow(steps)
    summary = _summary(metrics_rows, prediction, latest_scan, fuzzy)
    live_metrics = running_step(project.id, "metrics")
    if live_metrics:
        summary.total_files = live_metrics.total or None
        summary.metrics_files_completed = live_metrics.done if live_metrics.total else None
        summary.metrics_files_failed = None
    artifacts = DashboardArtifacts(
        latest_sca_scan_id=str(latest_scan.id) if latest_scan else None,
        latest_risk_assessment_id=str(fuzzy.id) if fuzzy else None,
        combined_report_available=report_step.status == "ready",
    )
    timestamps = _activity_timestamps(project, metrics_rows, prediction, latest_scan, fuzzy)

    return DashboardProjectSummary(
        project=DashboardProjectInfo(
            id=str(project.id),
            name=project.name,
            repo_full_name=project.repo_full_name,
            branch=project.branch,
            status=project.status.value if hasattr(project.status, "value") else str(project.status),
            current_commit_sha=current_commit,
            created_at=project.created_at,
            updated_at=project.updated_at,
            last_activity_at=timestamps["last_activity_at"],
            last_analysis_started_at=timestamps["last_analysis_started_at"],
            last_analysis_completed_at=timestamps["last_analysis_completed_at"],
        ),
        workflow=workflow,
        summary=summary,
        artifacts=artifacts,
    )


def _repository_step(project: Project) -> DashboardStepStatus:
    return DashboardStepStatus(
        status="ready",
        label="Repository connected",
        commit_sha=project.last_commit_sha,
        current_commit_sha=project.last_commit_sha,
        is_current_commit=True,
        completed_at=project.created_at,
        updated_at=project.updated_at,
        progress_percent=100,
        artifact_id=str(project.id),
        artifact_available=True,
    )


def _running_step(label: str, commit_sha: str, percent: int = 0) -> DashboardStepStatus:
    return DashboardStepStatus(
        status="running",
        label=label,
        commit_sha=commit_sha,
        current_commit_sha=commit_sha,
        is_current_commit=True,
        progress_percent=percent,
    )


def _failed_step(label: str, commit_sha: str, message: str) -> DashboardStepStatus:
    return DashboardStepStatus(
        status="failed",
        label=label,
        commit_sha=commit_sha,
        current_commit_sha=commit_sha,
        is_current_commit=True,
        progress_percent=0,
        error_message=message,
    )


def _metrics_step(project: Project, rows: list[FileMetrics]) -> DashboardStepStatus:
    live = running_step(project.id, "metrics")
    if live:
        label = (
            f"Extracting metrics ({live.done}/{live.total} files)"
            if live.total
            else "Downloading repository"
        )
        return _running_step(label, project.last_commit_sha, live.percent)

    if not rows:
        return _step("not_started", "Metrics not started", project.last_commit_sha)

    latest_commit = _latest_commit(rows)
    is_current = latest_commit == project.last_commit_sha
    relevant = [row for row in rows if row.commit_sha == latest_commit]
    pending = sum(1 for row in relevant if row.status == ExtractionStatus.PENDING)
    failed = [row for row in relevant if row.status == ExtractionStatus.FAILED]
    completed = sum(1 for row in relevant if row.status == ExtractionStatus.COMPLETED)
    total = len(relevant)

    if not is_current:
        status_value = "stale"
        label = "Metrics are stale"
    elif pending:
        status_value = "running"
        label = "Metrics extraction running"
    elif completed:
        status_value = "ready"
        label = "Metrics ready"
    else:
        status_value = "failed"
        label = "Metrics extraction failed"

    return DashboardStepStatus(
        status=status_value,
        label=label,
        commit_sha=latest_commit,
        current_commit_sha=project.last_commit_sha,
        is_current_commit=is_current,
        started_at=min((row.created_at for row in relevant), default=None),
        completed_at=max((row.created_at for row in relevant), default=None) if not pending else None,
        updated_at=max((row.created_at for row in relevant), default=None),
        progress_percent=round(((completed + len(failed)) / total) * 100) if total else 0,
        error_message="; ".join(row.error_message for row in failed if row.error_message) or None,
        artifact_id=latest_commit,
        artifact_available=completed > 0,
    )


def _prediction_step(
    project: Project,
    analysis: DefectPredictionAnalysis | None,
) -> DashboardStepStatus:
    if running_step(project.id, "ml"):
        return _running_step("Predicting defects", project.last_commit_sha)
    failure = step_failure(project.id, "ml", project.last_commit_sha)
    if failure:
        return _failed_step("Defect prediction failed", project.last_commit_sha, failure)
    if analysis is None:
        return _step("not_started", "Predictions not generated", project.last_commit_sha)

    is_current = analysis.commit_sha == project.last_commit_sha
    return DashboardStepStatus(
        status="ready" if is_current else "stale",
        label="Predictions ready" if is_current else "Predictions are stale",
        commit_sha=analysis.commit_sha,
        current_commit_sha=project.last_commit_sha,
        is_current_commit=is_current,
        started_at=analysis.created_at,
        completed_at=analysis.updated_at,
        updated_at=analysis.updated_at,
        progress_percent=100,
        artifact_id=str(analysis.id),
        artifact_available=True,
    )


def _sca_step(project: Project, scan: ScanAnalysis | None) -> DashboardStepStatus:
    if scan is None:
        return _step("not_started", "Static analysis not started", project.last_commit_sha)

    is_current = scan.commit_sha == project.last_commit_sha
    if not is_current and scan.status == "completed":
        status_value = "stale"
        label = "Static analysis is stale"
    elif scan.status == "queued":
        status_value = "queued"
        label = "Static analysis queued"
    elif scan.status in RUNNING_SCAN_STATUSES:
        status_value = "running"
        label = scan.progress or "Static analysis running"
    elif scan.status == "failed":
        status_value = "failed"
        label = "Static analysis failed"
    elif scan.status == "completed":
        status_value = "ready"
        label = "Static analysis ready"
    else:
        status_value = "running"
        label = "Static analysis running"

    return DashboardStepStatus(
        status=status_value,
        label=label,
        commit_sha=scan.commit_sha,
        current_commit_sha=project.last_commit_sha,
        is_current_commit=is_current,
        started_at=scan.started_at or scan.created_at,
        completed_at=scan.completed_at or scan.risk_ready_at,
        updated_at=scan.completed_at or scan.risk_ready_at or scan.started_at or scan.created_at,
        progress_percent=_scan_progress(scan),
        error_message=scan.error_message,
        artifact_id=str(scan.id),
        artifact_available=scan.status in READY_SCAN_STATUSES,
    )


def _risk_step(
    project: Project,
    analysis: FuzzyLogicAnalysis | None,
    scan: ScanAnalysis | None,
) -> DashboardStepStatus:
    if running_step(project.id, "risk"):
        return _running_step("Assessing risk", project.last_commit_sha)
    failure = step_failure(project.id, "risk", project.last_commit_sha)
    if failure:
        return _failed_step("Risk assessment failed", project.last_commit_sha, failure)
    if analysis is None:
        return _step("not_started", "Risk assessment not generated", project.last_commit_sha)

    commit_current = analysis.commit_sha == project.last_commit_sha
    scan_current = (
        scan is None
        or analysis.scan_cache_key == fuzzy_service.scan_cache_key(str(scan.id))
    )
    is_current = commit_current and scan_current
    return DashboardStepStatus(
        status="ready" if is_current else "stale",
        label="Risk assessment ready" if is_current else "Risk assessment is stale",
        commit_sha=analysis.commit_sha,
        current_commit_sha=project.last_commit_sha,
        is_current_commit=is_current,
        started_at=analysis.created_at,
        completed_at=analysis.updated_at,
        updated_at=analysis.updated_at,
        progress_percent=100,
        artifact_id=str(analysis.id),
        artifact_available=True,
    )


def _report_step(
    project: Project,
    prediction: DashboardStepStatus,
    sca: DashboardStepStatus,
    risk: DashboardStepStatus,
    fuzzy: FuzzyLogicAnalysis | None,
) -> DashboardStepStatus:
    ready = all(step.status == "ready" for step in (prediction, sca, risk))
    missing = [
        step.label
        for step in (prediction, sca, risk)
        if step.status != "ready"
    ]
    return DashboardStepStatus(
        status="ready" if ready else _first_blocking_status(prediction, sca, risk),
        label="Combined report available" if ready else "Combined report not ready",
        commit_sha=project.last_commit_sha if ready else None,
        current_commit_sha=project.last_commit_sha,
        is_current_commit=ready,
        completed_at=fuzzy.updated_at if ready and fuzzy else None,
        updated_at=fuzzy.updated_at if fuzzy else None,
        progress_percent=100 if ready else 0,
        error_message=None if ready else "Missing report prerequisites: " + ", ".join(missing),
        artifact_available=ready,
    )


def _workflow(steps: dict[str, DashboardStepStatus]) -> DashboardWorkflow:
    ready_count = sum(1 for name in WORKFLOW_ORDER if steps[name].status == "ready")
    progress = sum(_step_percent(steps[name]) for name in PROGRESS_STEPS) // len(PROGRESS_STEPS)

    if any(step.status == "failed" for step in steps.values()):
        overall = "failed"
    elif any(step.status == "running" for step in steps.values()):
        overall = "running"
    elif any(step.status == "queued" for step in steps.values()):
        overall = "queued"
    elif any(step.status == "stale" for step in steps.values()):
        overall = "stale"
    elif ready_count == len(WORKFLOW_ORDER):
        overall = "ready"
    else:
        overall = "not_started"

    next_step = next(
        (name for name in WORKFLOW_ORDER if steps[name].status != "ready"),
        "report" if overall == "ready" else None,
    )
    return DashboardWorkflow(
        overall_status=overall,
        progress_percent=progress,
        next_step=next_step,
        next_step_label=NEXT_STEP_LABELS.get(next_step or "", "No action needed"),
        steps=steps,
    )


def _summary(
    rows: list[FileMetrics],
    prediction: DefectPredictionAnalysis | None,
    scan: ScanAnalysis | None,
    fuzzy: FuzzyLogicAnalysis | None,
) -> DashboardAnalysisSummary:
    current_rows = rows
    risk_summary = (fuzzy.result_json or {}).get("project_summary", {}) if fuzzy else {}
    return DashboardAnalysisSummary(
        total_files=len(current_rows) or None,
        metrics_files_completed=sum(1 for row in current_rows if row.status == ExtractionStatus.COMPLETED) or None,
        metrics_files_failed=sum(1 for row in current_rows if row.status == ExtractionStatus.FAILED) or None,
        ml_total_files=prediction.total_files if prediction else None,
        ml_defective_files=prediction.defective_files if prediction else None,
        ml_defect_ratio=prediction.defect_ratio if prediction else None,
        sca_issue_count=scan.total_issues if scan else None,
        sca_high_severity_count=_high_severity_count(scan),
        risk_level=risk_summary.get("overall_risk_level"),
        risk_score=risk_summary.get("overall_risk_score"),
        risk_total_files=risk_summary.get("total_files"),
        risk_outlier_count=risk_summary.get("outlier_count"),
    )


def _activity_timestamps(
    project: Project,
    rows: list[FileMetrics],
    prediction: DefectPredictionAnalysis | None,
    scan: ScanAnalysis | None,
    fuzzy: FuzzyLogicAnalysis | None,
) -> dict[str, datetime | None]:
    starts = [project.created_at]
    completions = [project.updated_at]
    starts.extend(row.created_at for row in rows)
    completions.extend(row.created_at for row in rows)
    if prediction:
        starts.append(prediction.created_at)
        completions.append(prediction.updated_at)
    if scan:
        starts.append(scan.started_at or scan.created_at)
        if scan.completed_at or scan.risk_ready_at:
            completions.append(scan.completed_at or scan.risk_ready_at)
    if fuzzy:
        starts.append(fuzzy.created_at)
        completions.append(fuzzy.updated_at)

    return {
        "last_activity_at": max((value for value in completions if value), default=project.updated_at),
        "last_analysis_started_at": max((value for value in starts if value), default=None),
        "last_analysis_completed_at": max((value for value in completions if value), default=None),
    }


def _step(
    status_value: str,
    label: str,
    current_commit: str | None,
) -> DashboardStepStatus:
    return DashboardStepStatus(
        status=status_value,
        label=label,
        current_commit_sha=current_commit,
        progress_percent=0,
    )


def _latest_commit(rows: list[FileMetrics]) -> str | None:
    latest = max(rows, key=lambda row: row.created_at)
    return latest.commit_sha


def _step_percent(step: DashboardStepStatus) -> int:
    if step.status == "ready":
        return 100
    if step.status in ("queued", "running"):
        return step.progress_percent or 0
    return 0


def _scan_progress(scan: ScanAnalysis) -> int:
    """CodeQL reports no percentage, so each stage has a fixed value."""
    llm_total = (scan.cache_metadata or {}).get("llm_total")
    if scan.status == "llm_enriching" and llm_total:
        return 90 + 9 * scan.cache_metadata["llm_done"] // llm_total
    return {
        "queued": 5,
        "fetching": 15,
        "detecting": 25,
        "db_resolving": 35,
        "db_creating": 45,
        "analyzing": 65,
        "parsing": 80,
        "risk_ready": 90,
        "llm_enriching": 90,
        "completed": 100,
        "failed": 100,
    }.get(scan.status, 50)


def _first_blocking_status(*steps: DashboardStepStatus) -> str:
    for status_value in ("failed", "running", "queued", "stale"):
        if any(step.status == status_value for step in steps):
            return status_value
    return "not_started"


def _high_severity_count(scan: ScanAnalysis | None) -> int | None:
    if scan is None or not scan.issues:
        return None
    high = {"critical", "error", "high"}
    return sum(
        1
        for issue in scan.issues
        if str(issue.get("severity") or "").lower() in high
    )
