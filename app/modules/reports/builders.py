"""Report builders and section assembly helpers."""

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
from app.modules.reports.schemas import (
    AnalysisReport,
    CombinedReport,
    ReportChapter,
    ReportSection,
    ReportTable,
)
from app.modules.reports.utils import *
from app.modules.scans import repository as scan_repository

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
    all_probabilities = [
        float(item.get("defect_probability") or 0.0)
        for item in predictions
    ]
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
            "average_defect_probability": round(_average(all_probabilities), 4),
            "max_defect_probability": round(max(all_probabilities), 4) if all_probabilities else 0.0,
            "probability_bands": _count_probability_bands(predictions),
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
                "confidence": item.get("confidence"),
                "key_factors": item.get("key_factors"),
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
                "rule_id": item.get("rule_id"),
                "file_path": item.get("file"),
                "severity": item.get("severity"),
                "category": item.get("category"),
                "security_severity": item.get("security_severity"),
                "message": item.get("message"),
                "occurrences": item.get("occurrences"),
                "developer_action": _sca_developer_action(item),
                "cwe": ", ".join(_extract_cwes(item)),
                "llm_summary": _llm_field(item, "summary"),
                "llm_classification": _llm_field(item, "classification"),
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

async def _get_report_scan(db: AsyncSession, project: Project) -> Any | None:
    ready_scan = await scan_repository.get_latest_scan_by_project_statuses(
        db,
        project.id,
        READY_SCAN_STATUSES,
        commit_sha=project.last_commit_sha,
    )
    if ready_scan:
        return ready_scan
    return await scan_repository.get_latest_scan_by_project(db, project.id)


def _ensure_report_ready(report: AnalysisReport) -> None:
    if report.status == "Ready":
        return
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            f"{report.analysis_label} report is not ready. "
            "Complete the required analysis successfully before generating the report."
        ),
    )


def _ensure_required_sections_ready(
    sections: dict[str, ReportSection],
    *,
    required: tuple[str, ...],
) -> None:
    not_ready = [
        _label(name)
        for name in required
        if sections.get(name) is None or sections[name].status != "Ready"
    ]
    if not_ready:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Project report is not ready. Complete these analyses first: "
                + ", ".join(not_ready)
                + "."
            ),
        )


def _project_payload(project: Project) -> dict[str, Any]:
    return {
        "id": str(project.id),
        "name": project.name,
        "repo_full_name": project.repo_full_name,
        "branch": project.branch,
        "commit_sha": project.last_commit_sha,
    }

async def _build_defect_prediction_report(
    *,
    project: Project,
    generated_at: datetime,
    prediction_service: PredictionService,
    metric_counts: dict[str, int],
    metrics_rows: list[FileMetrics],
) -> AnalysisReport:
    section = await _build_prediction_section(
        prediction_service,
        project.id,
        metric_counts,
        metrics_rows,
    )
    predictions = section.items
    metric_lookup = _metrics_by_path(metrics_rows)
    defect_ratio = float(section.summary.get("defect_ratio") or 0.0)
    risk_level = (
        _defect_overall_risk(
            defect_ratio,
            [float(section.summary.get("max_defect_probability") or 0.0)],
        )
        if section.status == "Ready"
        else "Unavailable"
    )
    probability_bands = section.summary.get("probability_bands") or _count_probability_bands(predictions)
    top_directories = _top_path_groups(
        predictions,
        path_key="file_path",
        weight_key="defect_probability",
    )
    insights = _defect_insights(
        section=section,
        probability_bands=probability_bands,
        top_directories=top_directories,
    )
    recommendations = _defect_recommendations(risk_level, predictions)
    project_payload = _project_payload(project)

    chapters = _standard_chapters(
        project=project_payload,
        generated_at=generated_at,
        analysis_label="Defect Prediction",
        status=section.status,
        executive_summary={
            "overall_risk_level": risk_level,
            "total_files": section.summary.get("total_files", metric_counts.get("total", 0)),
            "predicted_defective_files": section.summary.get("defective_files", 0),
            "defect_ratio": _percent(defect_ratio),
            "average_probability": _percent(section.summary.get("average_defect_probability")),
            "highest_probability": _percent(section.summary.get("max_defect_probability")),
        },
        methodology=[
            "Inputs: completed JM1 metrics for source files.",
            "Scoring: files are ranked by predicted defect probability.",
            "Risk bands: Low <25%, Medium 25-49%, High 50-74%, Very High >=75%.",
        ],
        findings_summary=_status_summary(
            section.status,
            ready_text="The table ranks the files most likely to contain defects.",
        ),
        findings_tables=[
            ReportTable(
                title="Top Defect-Prone Files",
                columns=[
                    "file_path",
                    "defect_probability",
                    "risk_band",
                    "loc_total",
                    "cyclomatic_complexity",
                    "interpretation",
                ],
                rows=[
                    {
                        "file_path": item.get("file_path"),
                        "defect_probability": _percent(item.get("defect_probability")),
                        "risk_band": _probability_band(item.get("defect_probability")),
                        "is_defective": item.get("is_defective"),
                        "loc_total": _metric_value(metric_lookup, item.get("file_path"), "LOC_TOTAL"),
                        "cyclomatic_complexity": _metric_value(
                            metric_lookup,
                            item.get("file_path"),
                            "CYCLOMATIC_COMPLEXITY",
                        ),
                        "interpretation": _defect_file_interpretation(item, metric_lookup),
                    }
                    for item in predictions[:10]
                ],
            )
        ],
        insight_tables=[
            ReportTable(
                title="Probability Distribution",
                columns=["band", "files"],
                rows=[
                    {"band": band, "files": count}
                    for band, count in probability_bands.items()
                ],
            ),
            ReportTable(
                title="Most Affected Areas",
                columns=["area", "items", "average_score"],
                rows=top_directories,
            ),
            ReportTable(
                title="Complexity Signals For Risky Files",
                columns=["file_path", "loc_total", "cyclomatic_complexity", "testing_priority"],
                rows=[
                    {
                        "file_path": item.get("file_path"),
                        "loc_total": _metric_value(metric_lookup, item.get("file_path"), "LOC_TOTAL"),
                        "cyclomatic_complexity": _metric_value(
                            metric_lookup,
                            item.get("file_path"),
                            "CYCLOMATIC_COMPLEXITY",
                        ),
                        "testing_priority": _testing_priority(item),
                    }
                    for item in predictions[:10]
                ],
            ),
        ],
        insights=insights,
        recommendations=recommendations,
        appendix_tables=[
            ReportTable(
                title="Run Metadata",
                columns=["metric", "value"],
                rows=_dict_table_rows(
                    {
                        "metrics_status": _metric_status_text(metric_counts),
                        "completed_metric_files": metric_counts.get("COMPLETED", 0),
                        "failed_metric_files": metric_counts.get("FAILED", 0),
                        "pending_metric_files": metric_counts.get("PENDING", 0),
                    }
                ),
            )
        ],
        notes=section.notes,
    )

    return AnalysisReport(
        project=project_payload,
        generated_at=generated_at,
        analysis_type="defect_prediction",
        analysis_label="Defect Prediction",
        status=section.status,
        executive_summary={
            "overall_risk_level": risk_level,
            "total_files": section.summary.get("total_files", metric_counts.get("total", 0)),
            "predicted_defective_files": section.summary.get("defective_files", 0),
            "defect_ratio": _percent(defect_ratio),
            "average_probability": _percent(section.summary.get("average_defect_probability")),
            "highest_probability": _percent(section.summary.get("max_defect_probability")),
        },
        chapters=chapters,
        recommendations=recommendations,
        insights=insights,
    )


def _build_sca_report(
    *,
    project: Project,
    generated_at: datetime,
    latest_scan: Any | None,
) -> AnalysisReport:
    section = _build_sca_section(latest_scan)
    issues = latest_scan.issues if latest_scan and latest_scan.issues else []
    severity_counts = _severity_counts_from_scan(latest_scan, issues)
    category_counts = _count_by(issues, "category")
    cwe_counts = _cwe_counts(issues)
    rule_counts = _count_by(issues, "rule_id")
    risk_family_counts = _security_maintainability_counts(issues)
    top_files = _top_issue_files(issues)
    risk_level = _sca_overall_risk(severity_counts, section.status)
    insights = _sca_insights(
        section,
        severity_counts,
        category_counts,
        top_files,
        cwe_counts,
        risk_family_counts,
    )
    recommendations = _sca_recommendations(risk_level, issues)
    project_payload = _project_payload(project)
    executive_summary = {
        "overall_risk_level": risk_level,
        "total_issues": section.summary.get("total_issues", 0),
        "critical_or_high": _sum_keys(severity_counts, {"critical", "error", "high"}),
        "most_common_category": _top_count_label(category_counts),
        "most_common_cwe": _top_count_label(cwe_counts),
        "security_findings": risk_family_counts.get("security", 0),
        "maintainability_findings": risk_family_counts.get("maintainability", 0),
        "affected_files": len(top_files),
    }

    chapters = _standard_chapters(
        project=project_payload,
        generated_at=generated_at,
        analysis_label="SCA",
        status=section.status,
        executive_summary=executive_summary,
        methodology=[
            "Inputs: latest completed or risk-ready SCA scan for the project commit.",
            "Grouping: findings are grouped by severity, category, CWE, rule, and affected file.",
            "Priority: security findings and high-severity issues are treated as the first remediation queue.",
        ],
        findings_summary=_status_summary(
            section.status,
            ready_text="The table lists the most severe findings from the latest scan.",
        ),
        findings_tables=[
            ReportTable(
                title="Top SCA Findings",
                columns=[
                    "file_path",
                    "severity",
                    "rule_id",
                    "cwe",
                    "security_severity",
                    "developer_action",
                ],
                rows=section.items,
            )
        ],
        insight_tables=[
            ReportTable(
                title="Severity Distribution",
                columns=["severity", "issues"],
                rows=[{"severity": key, "issues": value} for key, value in severity_counts.items()],
            ),
            ReportTable(
                title="Category Distribution",
                columns=["category", "issues"],
                rows=[{"category": key, "issues": value} for key, value in category_counts.items()],
            ),
            ReportTable(
                title="Most Affected Files",
                columns=["file_path", "issues", "highest_severity"],
                rows=top_files[:10],
            ),
            ReportTable(
                title="Security vs Maintainability",
                columns=["finding_type", "issues"],
                rows=[
                    {"finding_type": key, "issues": value}
                    for key, value in risk_family_counts.items()
                ],
            ),
            ReportTable(
                title="Top CWE Patterns",
                columns=["cwe", "issues"],
                rows=[
                    {"cwe": key, "issues": value}
                    for key, value in sorted(
                        cwe_counts.items(),
                        key=lambda item: item[1],
                        reverse=True,
                    )[:10]
                ],
            ),
            ReportTable(
                title="Top Rules",
                columns=["rule_id", "issues"],
                rows=[
                    {"rule_id": key, "issues": value}
                    for key, value in sorted(
                        rule_counts.items(),
                        key=lambda item: item[1],
                        reverse=True,
                    )[:10]
                ],
            ),
        ],
        insights=insights,
        recommendations=recommendations,
        appendix_tables=[
            ReportTable(
                title="Run Metadata",
                columns=["metric", "value"],
                rows=_dict_table_rows(section.summary),
            )
        ],
        notes=section.notes,
    )

    return AnalysisReport(
        project=project_payload,
        generated_at=generated_at,
        analysis_type="sca",
        analysis_label="SCA",
        status=section.status,
        executive_summary=executive_summary,
        chapters=chapters,
        recommendations=recommendations,
        insights=insights,
    )


def _build_fl_report(
    *,
    project: Project,
    generated_at: datetime,
    fuzzy_result: dict | None,
    latest_scan_id: str | None,
) -> AnalysisReport:
    section = _build_fuzzy_section(fuzzy_result)
    summary = section.summary
    file_results = fuzzy_result.get("file_results") if fuzzy_result else []
    file_results = file_results if isinstance(file_results, list) else []
    risk_distribution = _fl_risk_distribution(summary, file_results)
    top_files = [
        {
            "file_path": item.get("file_path"),
            "risk_score": _round(item.get("risk_score")),
            "risk_level": item.get("risk_level"),
            "defect_probability": _percent(item.get("defect_probability")),
            "confidence": _percent(item.get("confidence")),
            "key_factors": _format_key_factors(item.get("key_factors")),
            "interpretation": _fl_file_interpretation(item),
            "explanation": item.get("explanation"),
        }
        for item in section.items
    ]
    risk_level = str(summary.get("overall_risk_level") or "Unavailable")
    insights = _fl_insights(section, risk_distribution, top_files)
    recommendations = _fl_recommendations(risk_level, top_files)
    project_payload = _project_payload(project)
    executive_summary = {
        "overall_risk_level": risk_level,
        "overall_risk_score": _round(summary.get("overall_risk_score")),
        "total_files": summary.get("total_files", len(file_results)),
        "outlier_count": summary.get("outlier_count", 0),
        "highest_risk_file": top_files[0]["file_path"] if top_files else None,
    }

    chapters = _standard_chapters(
        project=project_payload,
        generated_at=generated_at,
        analysis_label="Fuzzy Logic",
        status=section.status,
        executive_summary=executive_summary,
        methodology=[
            "Inputs: defect probability plus SCA alert and security-severity signals.",
            "Scoring: each file receives a fuzzy risk score from 0 to 100.",
            "Interpretation: risk levels and key factors explain why a file should be reviewed.",
        ],
        findings_summary=_status_summary(
            section.status,
            ready_text="The table ranks files by fuzzy risk score.",
        ),
        findings_tables=[
            ReportTable(
                title="Top Fuzzy Logic Risk Files",
                columns=[
                    "file_path",
                    "risk_score",
                    "risk_level",
                    "defect_probability",
                    "confidence",
                    "key_factors",
                    "interpretation",
                ],
                rows=top_files,
            )
        ],
        insight_tables=[
            ReportTable(
                title="Risk Level Distribution",
                columns=["risk_level", "files"],
                rows=[{"risk_level": key, "files": value} for key, value in risk_distribution.items()],
            )
        ],
        insights=insights,
        recommendations=recommendations,
        appendix_tables=[
            ReportTable(
                title="Run Metadata",
                columns=["metric", "value"],
                rows=_dict_table_rows(
                    {
                        **summary,
                        "scan_id": latest_scan_id,
                    }
                ),
            )
        ],
        notes=section.notes,
    )

    return AnalysisReport(
        project=project_payload,
        generated_at=generated_at,
        analysis_type="fl",
        analysis_label="Fuzzy Logic",
        status=section.status,
        executive_summary=executive_summary,
        chapters=chapters,
        recommendations=recommendations,
        insights=insights,
    )


def _standard_chapters(
    *,
    project: dict[str, Any],
    generated_at: datetime,
    analysis_label: str,
    status: str,
    executive_summary: dict[str, Any],
    methodology: list[str],
    findings_summary: str,
    findings_tables: list[ReportTable],
    insight_tables: list[ReportTable],
    insights: list[str],
    recommendations: list[str],
    appendix_tables: list[ReportTable],
    notes: list[str],
) -> list[ReportChapter]:
    return [
        ReportChapter(
            number=1,
            title="Report Context",
            summary=f"{analysis_label} report for {project.get('name') or 'the selected project'}.",
            tables=[
                ReportTable(
                    title="Project Snapshot",
                    columns=["field", "value"],
                    rows=_dict_table_rows(
                        {
                            "repository": project.get("repo_full_name") or "Unavailable",
                            "branch": project.get("branch") or "Unavailable",
                            "commit": _short_commit(project.get("commit_sha")),
                            "generated": _format_datetime(generated_at),
                        },
                        key_name="field",
                    ),
                )
            ],
        ),
        ReportChapter(
            number=2,
            title="Executive Summary",
            summary="Main risk signals and project-level interpretation.",
            bullets=_summary_bullets(executive_summary)[:4],
            tables=[
                ReportTable(
                    title="Key Metrics",
                    columns=["metric", "value"],
                    rows=_dict_table_rows(executive_summary),
                )
            ],
            notes=notes,
        ),
        ReportChapter(
            number=3,
            title="Analysis Methodology",
            summary="How the report interprets the available data.",
            bullets=methodology,
        ),
        ReportChapter(
            number=4,
            title="Key Findings",
            summary=findings_summary,
            tables=findings_tables,
        ),
        ReportChapter(
            number=5,
            title="Patterns and Risk Drivers",
            summary="Grouped evidence that explains where risk is concentrated.",
            bullets=insights,
            tables=insight_tables,
        ),
        ReportChapter(
            number=6,
            title="Recommended Actions",
            summary="Practical next steps ordered by remediation value.",
            bullets=recommendations,
        ),
        ReportChapter(
            number=7,
            title="Appendix",
            summary="Compact metadata for traceability.",
            tables=appendix_tables,
            notes=notes,
        ),
    ]

async def build_combined_report(
    *,
    db: AsyncSession,
    current_user: User,
    project_id: uuid.UUID,
    prediction_service: PredictionService,
) -> CombinedReport:
    """Build the combined 4-chapter project report.

    All three required analyses (Defect Prediction, SCA, Fuzzy Logic) must be
    complete before this function returns. Raises HTTP 409 with a clear message
    listing every missing or failed analysis.
    """
    project = await project_repository.get_by_id(db, project_id, current_user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    metrics_rows = await project_repository.get_metrics_by_project(db, project_id)
    metric_counts = await project_repository.get_status_counts(db, project_id)
    latest_scan = await _get_report_scan(db, project)
    fuzzy_analysis = await fuzzy_logic_repository.get_latest_for_project(
        db,
        project_id=project_id,
        commit_sha=project.last_commit_sha,
        scan_id=str(latest_scan.id) if latest_scan else None,
    )

    defect_section = await _build_prediction_section(
        prediction_service, project_id, metric_counts, metrics_rows
    )
    sca_section = _build_sca_section(latest_scan)
    fuzzy_section = _build_fuzzy_section(
        fuzzy_analysis.result_json if fuzzy_analysis else None
    )

    # â”€â”€ Readiness gate â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    not_ready: list[str] = []
    if defect_section.status != "Ready":
        not_ready.append("Defect Prediction")
    if sca_section.status != "Ready":
        not_ready.append("Static Code Analysis")
    if fuzzy_section.status != "Ready":
        not_ready.append("Fuzzy Logic Risk Assessment")
    if not_ready:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Combined report cannot be generated. "
                "The following analyses are not ready: "
                + ", ".join(not_ready)
                + ". Complete them and try again."
            ),
        )

    generated_at = datetime.now(timezone.utc)
    project_payload = _project_payload(project)

    # â”€â”€ Chapter data â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    defect_insights = _defect_insights(
        section=defect_section,
        probability_bands=defect_section.summary.get("probability_bands")
            or _count_probability_bands(defect_section.items),
        top_directories=_top_path_groups(
            defect_section.items, path_key="file_path", weight_key="defect_probability"
        ),
    )
    defect_recs = _defect_recommendations(
        _defect_overall_risk(
            float(defect_section.summary.get("defect_ratio") or 0.0),
            [float(defect_section.summary.get("max_defect_probability") or 0.0)],
        ),
        defect_section.items,
    )

    issues = latest_scan.issues if latest_scan and latest_scan.issues else []
    severity_counts = _severity_counts_from_scan(latest_scan, issues)
    category_counts = _count_by(issues, "category")
    cwe_counts = _cwe_counts(issues)
    rule_counts = _count_by(issues, "rule_id")
    risk_family_counts = _security_maintainability_counts(issues)
    top_issue_files = _top_issue_files(issues)
    sca_risk_level = _sca_overall_risk(severity_counts, sca_section.status)
    sca_insights_list = _sca_insights(
        sca_section, severity_counts, category_counts, top_issue_files,
        cwe_counts, risk_family_counts,
    )
    sca_recs = _sca_recommendations(sca_risk_level, issues)

    fuzzy_summary = fuzzy_section.summary
    fuzzy_file_results = (
        fuzzy_analysis.result_json.get("file_results") or []
        if fuzzy_analysis and fuzzy_analysis.result_json
        else []
    )
    risk_distribution = _fl_risk_distribution(fuzzy_summary, fuzzy_file_results)
    top_fuzzy_files = [
        {
            "file_path": item.get("file_path"),
            "risk_score": _round(item.get("risk_score")),
            "risk_level": item.get("risk_level"),
            "defect_probability": _percent(item.get("defect_probability")),
            "confidence": _percent(item.get("confidence")),
            "key_factors": _format_key_factors(item.get("key_factors")),
            "interpretation": _fl_file_interpretation(item),
        }
        for item in fuzzy_section.items
    ]
    fl_risk_level = str(fuzzy_summary.get("overall_risk_level") or "Unknown")
    fl_insights_list = _fl_insights(fuzzy_section, risk_distribution, top_fuzzy_files)
    fl_recs = _fl_recommendations(fl_risk_level, top_fuzzy_files)

    metric_lookup = _metrics_by_path(metrics_rows)
    probability_bands = defect_section.summary.get("probability_bands") \
        or _count_probability_bands(defect_section.items)

    # â”€â”€ derived counts used across all chapters â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    total_files     = defect_section.summary.get("total_files") or metric_counts.get("total", 0)
    defective_files = int(defect_section.summary.get("defective_files") or 0)
    defect_ratio    = float(defect_section.summary.get("defect_ratio") or 0.0)
    max_prob        = float(defect_section.summary.get("max_defect_probability") or 0.0)
    top_defect_files = defect_section.items[:10]
    top_dir_rows    = _top_path_groups(
        defect_section.items, path_key="file_path", weight_key="defect_probability"
    )

    total_sca_issues  = int(sca_section.summary.get("total_issues") or 0)
    high_sca          = _sum_keys(severity_counts, {"critical", "error", "high"})
    security_count    = risk_family_counts.get("security", 0)
    maintainability_count = risk_family_counts.get("maintainability", 0)

    total_fuzzy_files = int(fuzzy_summary.get("total_files") or len(fuzzy_file_results))
    outlier_count     = int(fuzzy_summary.get("outlier_count") or 0)
    overall_risk_score = _round(fuzzy_summary.get("overall_risk_score"))
    fl_label          = fl_risk_level.replace("_", " ").title()

    # â”€â”€ overall risk classification used in the introduction â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    project_risk_label = _combined_risk_label(defect_ratio, max_prob, high_sca, total_sca_issues, fl_risk_level)

    # â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # Chapter 1 â€” Introduction
    # â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    ch1 = ReportChapter(
        number=1,
        title="Introduction",
        summary=(
            f"This report presents the results of a multi-method software quality assessment "
            f"performed on the {project_payload.get('name') or 'selected'} project. "
            f"Three complementary analysis techniques were applied: "
            f"machine-learning defect prediction, static code analysis (SCA), and fuzzy-logic "
            f"risk scoring. Together they identify where defects are most likely to occur, "
            f"which existing code issues need immediate attention, and which files carry the "
            f"highest combined risk before the next release. "
            f"The overall project risk is assessed as {project_risk_label}."
        ),
        bullets=[
            # Purpose
            "Purpose â€” This report is intended for developers, QA engineers, and technical "
            "project leads who need a single, authoritative picture of code health and risk "
            "before a release or code review cycle.",

            # What ML defect prediction does
            "Defect Prediction (Chapter 2) â€” A trained ensemble model (Random Forest, "
            "XGBoost, SVM) analyses code-complexity metrics â€” cyclomatic complexity, "
            "Halstead volume, lines of code, branch count â€” and outputs a probability "
            "between 0 and 1 that each file contains a latent defect. Files above 50% "
            "probability are flagged as high-risk and should be prioritised for testing.",

            # What SCA does
            "Static Code Analysis (Chapter 3) â€” An automated scanner (CodeQL) inspects "
            "every file for known bug patterns, security vulnerabilities, and code-quality "
            "violations. Each finding is classified by severity (critical â†’ low) and mapped "
            "to a CWE category so developers can understand the nature of the risk and act "
            "on it directly.",

            # What fuzzy logic does
            "Fuzzy Logic Risk Assessment (Chapter 4) â€” A fuzzy inference engine combines "
            "the ML defect probability and the SCA alert severity for each file into a "
            "single composite risk score (0â€“100). This cross-analysis step surfaces files "
            "that look risky from both directions and may be missed by either tool alone.",

            # How to use this report
            "How to use this report â€” Start with Chapter 4 to see the files with the "
            "highest composite risk, then consult Chapter 2 for complexity context and "
            "Chapter 3 for the specific issues that need to be fixed.",
        ],
        tables=[
            ReportTable(
                title="Project Information",
                columns=["field", "value"],
                rows=_dict_table_rows(
                    {
                        "project_name":    project_payload.get("name") or "â€”",
                        "repository":      project_payload.get("repo_full_name") or "â€”",
                        "branch":          project_payload.get("branch") or "â€”",
                        "commit":          _short_commit(project_payload.get("commit_sha")),
                        "report_generated": _format_datetime(generated_at),
                        "overall_risk":    project_risk_label,
                    },
                    key_name="field",
                ),
            ),
            ReportTable(
                title="Analysis Summary",
                columns=["analysis", "scope", "headline_finding"],
                rows=[
                    {
                        "analysis": "Defect Prediction",
                        "scope": f"{total_files} files",
                        "headline_finding": (
                            f"{defective_files} files ({_percent(defect_ratio)}) predicted defective; "
                            f"highest probability {_percent(max_prob)}"
                        ),
                    },
                    {
                        "analysis": "Static Code Analysis",
                        "scope": f"{len(top_issue_files)} files with issues",
                        "headline_finding": (
                            f"{total_sca_issues} findings â€” {high_sca} high/critical, "
                            f"{security_count} security-related"
                        ),
                    },
                    {
                        "analysis": "Fuzzy Logic Risk",
                        "scope": f"{total_fuzzy_files} files",
                        "headline_finding": (
                            f"Overall risk score {overall_risk_score}/100 ({fl_label}); "
                            + (f"{outlier_count} statistical outlier(s) detected" if outlier_count else "no outliers detected")
                        ),
                    },
                ],
            ),
        ],
    )

    # â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # Chapter 2 â€” Defect Prediction
    # â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    overall_defect_risk = _defect_overall_risk(defect_ratio, [max_prob])
    risk_verdict = {
        "Critical": "an immediate code-quality intervention is required before release",
        "High":     "focused testing and code review of high-probability files is strongly advised",
        "Medium":   "targeted testing of flagged files will reduce release risk meaningfully",
        "Low":      "the codebase is in reasonable shape; continue routine testing practices",
    }.get(overall_defect_risk, "standard testing practices apply")

    ch2 = ReportChapter(
        number=2,
        title="Defect Prediction and ML Analysis",
        summary=(
            "Defect prediction uses an ensemble of machine-learning models trained on "
            "thousands of open-source projects. Each source file is represented by "
            "software metrics â€” including McCabe cyclomatic complexity (how many independent "
            "code paths exist), Halstead volume (a proxy for cognitive load), total lines of "
            "code, and branch count â€” which the model uses to estimate the probability that "
            "the file contains a latent defect. "
            f"For this project, {total_files} files were analysed. "
            f"{defective_files} ({_percent(defect_ratio)}) are predicted defective, "
            f"with the most at-risk file reaching {_percent(max_prob)} probability. "
            f"Based on these figures, the overall defect risk is {overall_defect_risk} â€” "
            f"{risk_verdict}."
        ),
        bullets=_build_defect_bullets(
            defect_section=defect_section,
            top_defect_files=top_defect_files,
            defect_ratio=defect_ratio,
            max_prob=max_prob,
            defective_files=defective_files,
            total_files=total_files,
            overall_risk=overall_defect_risk,
            metric_lookup=metric_lookup,
            probability_bands=probability_bands,
            top_dir_rows=top_dir_rows,
        ),
        tables=[
            ReportTable(
                title="Risk Distribution Across All Files",
                columns=["risk_band", "file_count", "share_of_codebase", "what_it_means"],
                rows=[
                    {
                        "risk_band": band,
                        "file_count": count,
                        "share_of_codebase": _percent(count / max(sum(probability_bands.values()), 1)),
                        "what_it_means": _band_meaning(band),
                    }
                    for band, count in probability_bands.items()
                ],
            ),
            ReportTable(
                title="Top Defect-Prone Files",
                columns=[
                    "file_path",
                    "defect_probability",
                    "cyclomatic_complexity",
                    "loc_total",
                    "why_risky",
                ],
                rows=[
                    {
                        "file_path": item.get("file_path"),
                        "defect_probability": _percent(item.get("defect_probability")),
                        "cyclomatic_complexity": _metric_value(
                            metric_lookup, item.get("file_path"), "CYCLOMATIC_COMPLEXITY"
                        ),
                        "loc_total": _metric_value(
                            metric_lookup, item.get("file_path"), "LOC_TOTAL"
                        ),
                        "why_risky": _defect_file_interpretation(item, metric_lookup),
                    }
                    for item in top_defect_files
                ],
            ),
            *(
                [ReportTable(
                    title="Most Affected Modules / Directories",
                    columns=["module_or_directory", "files_flagged", "average_defect_probability"],
                    rows=[
                        {
                            "module_or_directory": r.get("area") or r.get("module_or_directory") or str(r),
                            "files_flagged": r.get("items", "â€”"),
                            "average_defect_probability": r.get("average_score", "â€”"),
                        }
                        for r in top_dir_rows[:8]
                    ],
                )] if top_dir_rows else []
            ),
        ],
    )

    # â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # Chapter 3 â€” Static Code Analysis
    # â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    top_cwe = sorted(cwe_counts.items(), key=lambda kv: kv[1], reverse=True)[:5]
    top_category = sorted(category_counts.items(), key=lambda kv: kv[1], reverse=True)[:5]

    ch3 = ReportChapter(
        number=3,
        title="Static Code Analysis",
        summary=(
            "Static code analysis (SCA) inspects source code without executing it, "
            "searching for known bug patterns, security vulnerabilities, and code-quality "
            "violations using a curated rule library. Unlike runtime testing, SCA can "
            "surface entire categories of defects â€” injection flaws, unsafe API calls, "
            "resource leaks, dead code â€” that are difficult to trigger with conventional "
            "test suites. "
            f"The scan of this project produced {total_sca_issues} finding(s) "
            f"across {len(top_issue_files)} file(s). "
            f"Of these, {high_sca} are classified as high or critical severity and "
            "represent the most urgent remediation targets. "
            f"{security_count} finding(s) relate to security vulnerabilities "
            f"and {maintainability_count} relate to code quality or maintainability."
            + (
                f" The most common vulnerability class is {top_cwe[0][0]} "
                f"({top_cwe[0][1]} occurrence(s))."
                if top_cwe else ""
            )
        ),
        bullets=_build_sca_bullets(
            sca_section=sca_section,
            severity_counts=severity_counts,
            category_counts=category_counts,
            cwe_counts=cwe_counts,
            risk_family_counts=risk_family_counts,
            top_issue_files=top_issue_files,
            total_sca_issues=total_sca_issues,
            high_sca=high_sca,
            sca_risk_level=sca_risk_level,
        ),
        tables=[
            ReportTable(
                title="Findings by Severity",
                columns=["severity", "count", "percentage", "priority"],
                rows=[
                    {
                        "severity": key.title(),
                        "count": value,
                        "percentage": _percent(value / max(sum(severity_counts.values()), 1)),
                        "priority": _severity_priority_label(key),
                    }
                    for key, value in sorted(
                        severity_counts.items(),
                        key=lambda kv: _severity_rank(kv[0]),
                        reverse=True,
                    )
                    if value
                ],
            ),
            *(
                [ReportTable(
                    title="Top Vulnerability Classes (CWE)",
                    columns=["cwe", "occurrences", "description", "cwe_reference"],
                    rows=[
                        {
                            "cwe": key,
                            "occurrences": value,
                            "description": _cwe_description(key),
                            "cwe_reference": _cwe_url(key),
                        }
                        for key, value in top_cwe
                    ],
                )] if top_cwe else []
            ),
            ReportTable(
                title="Most Affected Files",
                columns=["file_path", "total_findings", "highest_severity", "recommended_action"],
                rows=[
                    {
                        "file_path": f["file_path"],
                        "total_findings": f["issues"],
                        "highest_severity": f.get("highest_severity", "").title(),
                        "recommended_action": _sca_developer_action(
                            {"severity": f.get("highest_severity")}
                        ),
                    }
                    for f in top_issue_files[:10]
                ],
            ),
            *(
                [ReportTable(
                    title="Findings by Category",
                    columns=["category", "count", "what_it_means"],
                    rows=[
                        {
                            "category": key.title(),
                            "count": value,
                            "what_it_means": _category_meaning(key),
                        }
                        for key, value in top_category
                        if value
                    ],
                )] if top_category else []
            ),
        ],
    )

    # â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # Chapter 4 â€” Fuzzy Logic Risk Assessment
    # â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    very_high = risk_distribution.get("very_high_risk", 0) + risk_distribution.get("very_high", 0)
    high_fl   = risk_distribution.get("high_risk", 0) + risk_distribution.get("high", 0)

    ch4 = ReportChapter(
        number=4,
        title="Fuzzy Logic Risk Assessment",
        summary=(
            "The fuzzy logic engine combines the outputs of the two preceding analyses into "
            "a single composite risk score per file. Rather than applying hard thresholds "
            "(e.g. 'if probability > 0.5 then risky'), fuzzy inference uses partial membership "
            "functions: a file with a defect probability of 0.6 and several medium-severity "
            "SCA findings is considered partially HIGH and partially MEDIUM risk, producing a "
            "nuanced score that more accurately reflects real-world uncertainty. "
            f"Across all {total_fuzzy_files} assessed file(s), the project receives an overall "
            f"risk score of {overall_risk_score}/100, placing it in the {fl_label} risk band."
            + (
                f" {very_high + high_fl} file(s) are in the high or very-high risk tier "
                "and should be addressed before the next release."
                if very_high + high_fl else ""
            )
            + (
                f" {outlier_count} statistical outlier(s) were identified â€” files whose "
                "combined score sits far above the project average and deserve immediate "
                "individual review."
                if outlier_count else ""
            )
        ),
        bullets=_build_fl_bullets(
            fuzzy_section=fuzzy_section,
            risk_distribution=risk_distribution,
            top_fuzzy_files=top_fuzzy_files,
            fl_risk_level=fl_risk_level,
            fl_label=fl_label,
            overall_risk_score=overall_risk_score,
            total_fuzzy_files=total_fuzzy_files,
            outlier_count=outlier_count,
            very_high=very_high,
            high_fl=high_fl,
        ),
        tables=[
            ReportTable(
                title="Project Risk Summary",
                columns=["metric", "value", "interpretation"],
                rows=[
                    {
                        "metric": "Overall Risk Score",
                        "value": f"{overall_risk_score} / 100",
                        "interpretation": _risk_score_interpretation(overall_risk_score),
                    },
                    {
                        "metric": "Overall Risk Level",
                        "value": fl_label,
                        "interpretation": _risk_level_interpretation(fl_risk_level),
                    },
                    {
                        "metric": "Files Assessed",
                        "value": str(total_fuzzy_files),
                        "interpretation": "Total files included in the fuzzy inference",
                    },
                    {
                        "metric": "Statistical Outliers",
                        "value": str(outlier_count),
                        "interpretation": (
                            "Files far above the project risk average; review individually"
                            if outlier_count else "None detected"
                        ),
                    },
                ],
            ),
            ReportTable(
                title="Risk Level Distribution",
                columns=["risk_level", "files", "percentage", "what_to_do"],
                rows=[
                    {
                        "risk_level": key.replace("_", " ").title(),
                        "files": value,
                        "percentage": _percent(value / max(total_fuzzy_files, 1)),
                        "what_to_do": _fl_tier_action(key),
                    }
                    for key, value in risk_distribution.items()
                    if value
                ],
            ),
            ReportTable(
                title="Highest-Risk Files",
                columns=[
                    "file_path",
                    "risk_score",
                    "risk_level",
                    "defect_probability",
                    "recommended_action",
                ],
                rows=[
                    {
                        "file_path": f.get("file_path"),
                        "risk_score": f.get("risk_score"),
                        "risk_level": str(f.get("risk_level") or "").replace("_", " ").title(),
                        "defect_probability": f.get("defect_probability"),
                        "recommended_action": _fl_file_action(f),
                    }
                    for f in top_fuzzy_files[:10]
                ],
            ),
        ],
    )

    chapters = [ch1, ch2, ch3, ch4]
    return CombinedReport(
        project=project_payload,
        generated_at=generated_at,
        chapters=chapters,
        insights={
            "defect_prediction": defect_insights,
            "sca": sca_insights_list,
            "fuzzy_logic": fl_insights_list,
        },
        recommendations={
            "defect_prediction": defect_recs,
            "sca": sca_recs,
            "fuzzy_logic": fl_recs,
        },
    )
