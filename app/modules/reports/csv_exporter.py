"""CSV export generation for combined reports."""

import csv
from io import StringIO
from typing import Any

from app.modules.reports.export_utils import analysis_highlights_table, short_commit, fmt_dt, about_report_bullets
from app.modules.reports.schemas import CombinedReport, ReportTable


FIELDNAMES = [
    "chapter",
    "chapter_title",
    "section",
    "table",
    "row",
    "metric",
    "value",
]


def generate_combined_csv(report: CombinedReport) -> str:
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDNAMES, lineterminator="\n")
    writer.writeheader()

    _write_table(
        writer,
        chapter="",
        chapter_title="",
        section="cover",
        table="Project Details",
        columns=["field", "value"],
        rows=[
            {"field": "Project", "value": report.project.get("name") or "Unavailable"},
            {"field": "Repository", "value": report.project.get("repo_full_name") or "Unavailable"},
            {"field": "Branch", "value": report.project.get("branch") or "Unavailable"},
            {"field": "Commit", "value": short_commit(report.project.get("commit_sha"))},
            {"field": "Generated", "value": fmt_dt(report.generated_at)},
        ],
    )

    writer.writerow(
        _row(
            "",
            "",
            "cover",
            "About This Report",
            "",
            "summary",
            (
                "This document presents the results of an automated multi-method "
                "quality assessment of the project's source code."
            ),
        )
    )

    for index, bullet in enumerate(about_report_bullets(), start=1):
        writer.writerow(_row("", "", "cover", "About This Report", index, "bullet", bullet))

    highlights = analysis_highlights_table(report)
    if highlights:
        _write_table(
            writer,
            chapter="",
            chapter_title="",
            section="cover",
            table="Analysis Highlights",
            columns=highlights.columns,
            rows=highlights.rows,
        )

    for chapter in report.chapters:
        if chapter.summary:
            writer.writerow(
                _row(chapter.number, chapter.title, "chapter_summary", "", "", "summary", chapter.summary)
            )
        for index, bullet in enumerate(chapter.bullets, start=1):
            writer.writerow(
                _row(chapter.number, chapter.title, "key_findings", "", index, "finding", bullet)
            )
        for table_index, table in enumerate(chapter.tables, start=2):
            _write_table(
                writer,
                chapter=chapter.number,
                chapter_title=chapter.title,
                section=f"{chapter.number}.{table_index}",
                table=table.title,
                columns=table.columns,
                rows=table.rows,
            )

    return buffer.getvalue()


def _write_table(
    writer: csv.DictWriter,
    *,
    chapter: int | str,
    chapter_title: str,
    section: str,
    table: str,
    columns: list[str],
    rows: list[dict[str, Any]],
) -> None:
    for row_index, table_row in enumerate(rows, start=1):
        for column in columns:
            writer.writerow(
                _row(
                    chapter,
                    chapter_title,
                    section,
                    table,
                    row_index,
                    column,
                    table_row.get(column),
                )
            )


def _row(
    chapter: int | str,
    chapter_title: str,
    section: str,
    table: str,
    row: int | str,
    metric: str,
    value: Any,
) -> dict[str, str]:
    return {
        "chapter": str(chapter),
        "chapter_title": chapter_title,
        "section": section,
        "table": table,
        "row": str(row),
        "metric": metric,
        "value": _stringify(value),
    }






def _stringify(value: Any) -> str:
    if isinstance(value, dict):
        return "; ".join(f"{key}={val}" for key, val in value.items())
    if isinstance(value, list):
        return "; ".join(str(item) for item in value)
    return "" if value is None else str(value)
