from typing import Any

from app.modules.reports.schemas import CombinedReport, ReportTable


def analysis_highlights_table(report: CombinedReport) -> ReportTable | None:
    chapter = next((item for item in report.chapters if item.number == 1), None)
    if chapter is None:
        return None
    return next(
        (
            table
            for table in chapter.tables
            if "summary" in table.title.lower() or "highlight" in table.title.lower()
        ),
        None,
    )


def short_commit(value: Any) -> str:
    text = str(value or "")
    return text[:12] if text else "Unavailable"


def fmt_dt(value: Any) -> str:
    try:
        from datetime import timezone

        return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return str(value)


def about_report_bullets() -> list[str]:
    return [
        (
            "Defect Prediction (Chapter 2) - A trained ensemble model (Random Forest, XGBoost, SVM) "
            "assigns each source file a defect probability based on code-complexity metrics such as "
            "cyclomatic complexity, Halstead volume, and lines of code."
        ),
        (
            "Static Code Analysis (Chapter 3) - An automated scanner (CodeQL) inspects every file "
            "for known bug patterns, security vulnerabilities mapped to CWE categories, and "
            "code-quality violations without executing the code."
        ),
        (
            "Fuzzy Logic Risk Assessment (Chapter 4) - A fuzzy inference engine combines the ML defect "
            "probability and the SCA alert severity per file into a composite risk score from 0 to 100, "
            "surfacing files that are risky from both perspectives."
        ),
    ]