"""PDF generation for project reports."""

from io import BytesIO
from typing import Any

from app.modules.reports.schemas import ProjectReport

INCH = 72.0


def generate_pdf(report: ProjectReport) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
    )

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=36,
        leftMargin=36,
        topMargin=36,
        bottomMargin=36,
        title=f"{report.project.get('name', 'Project')} Report",
    )
    styles = getSampleStyleSheet()
    story: list[Any] = []

    story.append(Paragraph(_escape(f"{report.project.get('name')} Report"), styles["Title"]))
    story.append(Spacer(1, 0.15 * inch))
    story.append(_kv_table(
        [
            ("Repository", report.project.get("repo_full_name")),
            ("Branch", report.project.get("branch")),
            ("Commit", report.project.get("commit_sha")),
            ("Generated", report.generated_at.isoformat()),
        ],
        styles,
    ))
    story.append(Spacer(1, 0.25 * inch))
    story.append(Paragraph("Executive Summary", styles["Heading2"]))
    story.append(_kv_table(_dict_rows(report.executive_summary), styles))
    story.append(PageBreak())

    story.append(Paragraph("Section Status", styles["Heading2"]))
    story.append(_table(
        [["Section", "Status"]]
        + [
            [_label(name), section.status]
            for name, section in report.sections.items()
        ],
        styles,
        [2.7 * inch, 2.0 * inch],
    ))
    story.append(Spacer(1, 0.2 * inch))

    for name, section in report.sections.items():
        story.append(Paragraph(_label(name), styles["Heading2"]))
        story.append(Paragraph(f"Status: {section.status}", styles["Normal"]))
        if section.notes:
            for note in section.notes[:3]:
                story.append(Paragraph(_escape(str(note)), styles["Normal"]))
        if section.summary:
            story.append(_kv_table(_dict_rows(section.summary), styles))
        if section.items:
            story.append(Spacer(1, 0.1 * inch))
            story.append(_items_table(section.items[:10], styles))
        story.append(Spacer(1, 0.25 * inch))

    doc.build(story)
    return buffer.getvalue()


def _items_table(items: list[dict[str, Any]], styles):
    keys = _display_keys(items)
    rows = [[_label(key) for key in keys]]
    for item in items:
        rows.append([_cell(item.get(key), styles) for key in keys])
    return _table(rows, styles, [(6.7 * INCH) / max(len(keys), 1)] * len(keys))


def _display_keys(items: list[dict[str, Any]]) -> list[str]:
    preferred = [
        "file_path",
        "diagram_name",
        "type",
        "severity",
        "risk_level",
        "risk_score",
        "defect_probability",
        "total_violations",
        "message",
        "explanation",
    ]
    keys = []
    available = {key for item in items for key in item.keys()}
    for key in preferred:
        if key in available:
            keys.append(key)
    for key in sorted(available):
        if key not in keys and key != "top_violations":
            keys.append(key)
    return keys[:5]


def _kv_table(rows: list[tuple[str, Any]], styles):
    return _table(
        [["Metric", "Value"]]
        + [[_label(key), _cell(value, styles)] for key, value in rows],
        styles,
        [2.0 * INCH, 4.6 * INCH],
    )


def _table(rows, styles, col_widths):
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle

    table = Table(rows, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d1d5db")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9fafb")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return table


def _dict_rows(data: dict[str, Any]) -> list[tuple[str, Any]]:
    return [(key, value) for key, value in data.items()]


def _cell(value: Any, styles):
    from reportlab.platypus import Paragraph

    if isinstance(value, dict):
        text = ", ".join(f"{_label(k)}: {v}" for k, v in value.items())
    elif isinstance(value, list):
        text = f"{len(value)} items"
    else:
        text = "" if value is None else str(value)
    return Paragraph(_escape(_truncate(text)), styles["BodyText"])


def _label(value: str) -> str:
    return value.replace("_", " ").title()


def _truncate(value: str, limit: int = 220) -> str:
    return value if len(value) <= limit else f"{value[: limit - 3]}..."


def _escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
