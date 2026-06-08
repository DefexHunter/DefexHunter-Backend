"""CSV export generation for project reports."""

import csv
from io import StringIO
from typing import Any

from app.modules.reports.schemas import ProjectReport


FIELDNAMES = [
    "section",
    "item",
    "metric",
    "value",
    "severity",
    "file_path",
    "status",
    "note",
]


def generate_csv(report: ProjectReport) -> str:
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDNAMES)
    writer.writeheader()

    for key, value in report.executive_summary.items():
        writer.writerow(_row("executive_summary", "", key, value, "Ready"))

    for section_name, section in report.sections.items():
        writer.writerow(_row(section_name, "", "status", section.status, section.status))
        for key, value in section.summary.items():
            writer.writerow(_row(section_name, "", key, value, section.status))
        for index, item in enumerate(section.items, start=1):
            base = {
                "section": section_name,
                "item": str(index),
                "severity": item.get("severity", ""),
                "file_path": item.get("file_path", ""),
                "status": section.status,
                "note": item.get("message") or item.get("explanation") or "",
            }
            for key, value in item.items():
                if key == "top_violations":
                    continue
                writer.writerow({**base, "metric": key, "value": _stringify(value)})
        for note in section.notes:
            writer.writerow(_row(section_name, "", "note", "", section.status, note=note))

    return buffer.getvalue()


def _row(
    section: str,
    item: str,
    metric: str,
    value: Any,
    status: str,
    *,
    note: str = "",
) -> dict[str, str]:
    return {
        "section": section,
        "item": item,
        "metric": metric,
        "value": _stringify(value),
        "severity": "",
        "file_path": "",
        "status": status,
        "note": note,
    }


def _stringify(value: Any) -> str:
    if isinstance(value, dict):
        return "; ".join(f"{key}={val}" for key, val in value.items())
    if isinstance(value, list):
        return "; ".join(str(item) for item in value)
    return "" if value is None else str(value)
