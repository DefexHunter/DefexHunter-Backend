"""Project report assembly service."""

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import User
from app.modules.fuzzy_logic import repository as fuzzy_logic_repository
from app.modules.metrics.models import ExtractionStatus, FileMetrics
from app.modules.projects import repository as project_repository
from app.modules.projects.models import Project
from app.modules.projects.service import PredictionInput, PredictionService
from app.modules.reports.schemas import ProjectReport, ReportSection
from app.modules.scans import repository as scan_repository
from app.modules.textual_analysis import repository as requirements_repository
from app.modules.diagram_analysis import repository as diagram_repository


READY_SCAN_STATUSES = {"risk_ready", "llm_enriching", "completed"}
IN_PROGRESS_SCAN_STATUSES = {
    "queued",
    "fetching",
    "detecting",
    "db_resolving",
    "db_creating",
    "analyzing",
    "parsing",
}


async def build_project_report(
    *,
    db: AsyncSession,
    current_user: User,
    project_id: uuid.UUID,
    prediction_service: PredictionService,
) -> ProjectReport:
    project = await project_repository.get_by_id(db, project_id, current_user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    metrics_rows = await project_repository.get_metrics_by_project(db, project_id)
    metric_counts = await project_repository.get_status_counts(db, project_id)
    latest_scan = await scan_repository.get_latest_scan_by_project(db, project_id)
    fuzzy_analysis = await fuzzy_logic_repository.get_latest_for_project(
        db,
        project_id=project_id,
        commit_sha=project.last_commit_sha,
        scan_id=str(latest_scan.id) if latest_scan else None,
    )
    requirements_analysis = await requirements_repository.get_active_for_project(
        db,
        project_id=project_id,
        commit_sha=project.last_commit_sha,
    )
    diagram_analyses = await diagram_repository.list_active_for_project(
        db,
        project_id=project_id,
        commit_sha=project.last_commit_sha,
    )

    sections = {
        "metrics": _build_metrics_section(metric_counts, metrics_rows),
        "defect_prediction": await _build_prediction_section(
            prediction_service,
            project_id,
            metric_counts,
            metrics_rows,
        ),
        "fuzzy_risk": _build_fuzzy_section(fuzzy_analysis.result_json if fuzzy_analysis else None),
        "sca": _build_sca_section(latest_scan),
        "requirements": _build_requirements_section(
            requirements_analysis.result_json if requirements_analysis else None,
            file_name=requirements_analysis.file_name if requirements_analysis else None,
        ),
        "diagrams": _build_diagrams_section(
            [analysis.result_json for analysis in diagram_analyses if analysis.result_json]
        ),
    }

    return ProjectReport(
        project=_project_payload(project),
        generated_at=datetime.now(timezone.utc),
        executive_summary=_executive_summary(sections),
        sections=sections,
    )


def _project_payload(project: Project) -> dict[str, Any]:
    return {
        "id": str(project.id),
        "name": project.name,
        "repo_full_name": project.repo_full_name,
        "branch": project.branch,
        "commit_sha": project.last_commit_sha,
    }


def _build_metrics_section(
    counts: dict[str, int],
    rows: list[FileMetrics],
) -> ReportSection:
    total = counts["total"]
    completed = counts["COMPLETED"]
    failed = counts["FAILED"]
    pending = counts["PENDING"]
    if total == 0:
        status_value = "Not Started"
    elif pending > 0:
        status_value = "In Progress"
    elif completed == 0 and failed > 0:
        status_value = "Failed"
    else:
        status_value = "Ready"

    completed_rows = [
        row for row in rows
        if row.status == ExtractionStatus.COMPLETED and isinstance(row.metrics_json, dict)
    ]
    loc_total = sum(_number(row.metrics_json, "LOC_TOTAL") for row in completed_rows)
    avg_complexity = _average(
        _number(row.metrics_json, "CYCLOMATIC_COMPLEXITY")
        for row in completed_rows
    )
    top_complex = sorted(
        completed_rows,
        key=lambda row: (
            _number(row.metrics_json, "CYCLOMATIC_COMPLEXITY"),
            _number(row.metrics_json, "LOC_TOTAL"),
        ),
        reverse=True,
    )[:10]

    return ReportSection(
        status=status_value,
        summary={
            "total_files": total,
            "completed": completed,
            "failed": failed,
            "pending": pending,
            "loc_total": loc_total,
            "avg_cyclomatic_complexity": round(avg_complexity, 2),
        },
        items=[
            {
                "file_path": row.file_path,
                "cyclomatic_complexity": _number(row.metrics_json, "CYCLOMATIC_COMPLEXITY"),
                "loc_total": _number(row.metrics_json, "LOC_TOTAL"),
            }
            for row in top_complex
        ],
    )


async def _build_prediction_section(
    prediction_service: PredictionService,
    project_id: uuid.UUID,
    counts: dict[str, int],
    rows: list[FileMetrics],
) -> ReportSection:
    if counts["total"] == 0:
        return ReportSection(status="Not Started")
    if counts["PENDING"] > 0:
        return ReportSection(status="In Progress")

    completed_rows = [
        row for row in rows
        if row.status == ExtractionStatus.COMPLETED and isinstance(row.metrics_json, dict)
    ]
    if not completed_rows:
        return ReportSection(
            status="Unavailable",
            notes=["No completed metrics are available for prediction."],
        )

    try:
        model_info = await prediction_service.get_model_info()
        if model_info.get("status") != "loaded":
            return ReportSection(
                status="Unavailable",
                notes=["The defect prediction model is not loaded."],
            )
        result = await prediction_service.predict_batch(
            project_id=str(project_id),
            files=[
                PredictionInput(file_path=row.file_path, metrics=row.metrics_json)
                for row in completed_rows
            ],
        )
    except Exception as exc:
        return ReportSection(
            status="Unavailable",
            notes=[f"Prediction could not be generated: {exc}"],
        )

    predictions = result.get("predictions", [])
    top_predictions = sorted(
        predictions,
        key=lambda item: item.get("defect_probability", 0.0),
        reverse=True,
    )[:10]
    return ReportSection(
        status="Ready",
        summary={
            "total_files": result.get("total_files", 0),
            "defective_files": result.get("defective_files", 0),
            "defect_ratio": result.get("defect_ratio", 0.0),
            "ensemble_weights": result.get("ensemble_weights", {}),
        },
        items=top_predictions,
    )


def _build_fuzzy_section(result: dict | None) -> ReportSection:
    if not result:
        return ReportSection(status="Not Started")

    summary = result.get("project_summary") or {}
    file_results = result.get("file_results") or []
    top_files = sorted(
        file_results,
        key=lambda item: item.get("risk_score", 0.0),
        reverse=True,
    )[:10]
    return ReportSection(
        status="Ready",
        summary=summary,
        items=[
            {
                "file_path": item.get("file_path"),
                "risk_score": item.get("risk_score"),
                "risk_level": item.get("risk_level"),
                "defect_probability": item.get("defect_probability"),
                "explanation": item.get("explanation"),
            }
            for item in top_files
        ],
    )


def _build_sca_section(scan: Any | None) -> ReportSection:
    if scan is None:
        return ReportSection(status="Not Started")
    if scan.status == "failed":
        section_status = "Failed"
    elif scan.status in READY_SCAN_STATUSES:
        section_status = "Ready"
    elif scan.status in IN_PROGRESS_SCAN_STATUSES:
        section_status = "In Progress"
    else:
        section_status = scan.status

    issues = scan.issues or []
    top_issues = sorted(
        issues,
        key=lambda item: _severity_rank(item.get("severity")),
        reverse=True,
    )[:10]
    notes = [scan.error_message] if scan.error_message else []
    return ReportSection(
        status=section_status,
        summary={
            "scan_id": str(scan.id),
            "scan_status": scan.status,
            "language": scan.language,
            "total_issues": scan.total_issues or 0,
            "statistics": scan.statistics or {},
            "branch": scan.branch,
            "commit_sha": scan.commit_sha,
        },
        items=[
            {
                "file_path": item.get("file"),
                "severity": item.get("severity"),
                "category": item.get("category"),
                "message": item.get("message"),
                "occurrences": item.get("occurrences"),
            }
            for item in top_issues
        ],
        notes=notes,
    )


def _build_requirements_section(
    result: dict | None,
    *,
    file_name: str | None,
) -> ReportSection:
    if not result:
        return ReportSection(status="Not Started")

    requirements = result.get("requirements") or []
    issues = result.get("issues") or []
    return ReportSection(
        status="Ready",
        summary={
            "file_name": file_name or result.get("file_name"),
            "total_requirements": len(requirements),
            "total_issues": len(issues),
            "by_severity": _count_by(issues, "severity"),
            "by_type": _count_by(issues, "type"),
        },
        items=[
            {
                "type": item.get("type"),
                "severity": item.get("severity"),
                "requirement_id": item.get("requirement_id") or item.get("requirement_id_a"),
                "flagged_phrase": item.get("flagged_phrase") or item.get("phrase_a"),
                "explanation": item.get("explanation"),
                "suggested_rewrite": item.get("suggested_rewrite"),
            }
            for item in sorted(
                issues,
                key=lambda item: _severity_rank(item.get("severity")),
                reverse=True,
            )[:10]
        ],
    )


def _build_diagrams_section(results: list[dict]) -> ReportSection:
    if not results:
        return ReportSection(status="Not Started")

    diagram_items = []
    total_violations = 0
    severity_counts = {"high": 0, "medium": 0, "low": 0}
    risk_counts: dict[str, int] = {}
    for result in results:
        summary = result.get("summary") or {}
        violations = result.get("violations") or []
        total_violations += int(summary.get("total_violations") or len(violations))
        for key in severity_counts:
            severity_counts[key] += int(summary.get(key) or 0)
        risk_level = str(summary.get("risk_level") or "unknown")
        risk_counts[risk_level] = risk_counts.get(risk_level, 0) + 1
        diagram_items.append(
            {
                "diagram_name": result.get("diagram_name"),
                "diagram_type": result.get("detected_type"),
                "format": result.get("detected_format"),
                "total_violations": summary.get("total_violations", len(violations)),
                "risk_level": summary.get("risk_level"),
                "risk_score": summary.get("risk_score"),
                "top_violations": [
                    {
                        "severity": item.get("severity"),
                        "category": item.get("category"),
                        "element": item.get("element"),
                        "description": item.get("description"),
                    }
                    for item in sorted(
                        violations,
                        key=lambda item: _severity_rank(item.get("severity")),
                        reverse=True,
                    )[:3]
                ],
            }
        )

    return ReportSection(
        status="Ready",
        summary={
            "total_diagrams": len(results),
            "total_violations": total_violations,
            "by_severity": severity_counts,
            "by_risk_level": risk_counts,
        },
        items=diagram_items,
    )


def _executive_summary(sections: dict[str, ReportSection]) -> dict[str, Any]:
    metrics = sections["metrics"].summary
    prediction = sections["defect_prediction"].summary
    fuzzy = sections["fuzzy_risk"].summary
    sca = sections["sca"].summary
    requirements = sections["requirements"].summary
    diagrams = sections["diagrams"].summary
    return {
        "overall_risk_level": fuzzy.get("overall_risk_level"),
        "overall_risk_score": fuzzy.get("overall_risk_score"),
        "total_files": metrics.get("total_files", 0),
        "defect_ratio": prediction.get("defect_ratio"),
        "sca_total_issues": sca.get("total_issues", 0),
        "requirements_total_issues": requirements.get("total_issues", 0),
        "diagram_total_violations": diagrams.get("total_violations", 0),
        "section_statuses": {
            key: section.status for key, section in sections.items()
        },
    }


def _number(data: dict | None, key: str) -> float:
    if not isinstance(data, dict):
        return 0.0
    value = data.get(key, 0)
    return float(value or 0)


def _average(values) -> float:
    numbers = list(values)
    if not numbers:
        return 0.0
    return sum(numbers) / len(numbers)


def _count_by(items: list[dict], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        value = str(item.get(key) or "unknown")
        counts[value] = counts.get(value, 0) + 1
    return counts


def _severity_rank(value: str | None) -> int:
    return {
        "critical": 5,
        "error": 4,
        "high": 4,
        "warning": 3,
        "medium": 3,
        "note": 2,
        "low": 2,
        "none": 1,
    }.get(str(value or "").lower(), 0)
