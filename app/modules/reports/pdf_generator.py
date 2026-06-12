"""PDF generation for combined reports with DOCX-matching structure."""

from html import escape
from io import BytesIO
from typing import Any

from app.modules.reports.export_utils import analysis_highlights_table, short_commit, fmt_dt, about_report_bullets
from app.modules.reports.schemas import CombinedReport, ReportTable


_HIGHLIGHT = "#BDD6EE"
_ZEBRA = "#F2F7FF"
_BLACK = "#000000"
_GRID = "#A6A6A6"
_LINK = "#1A56DB"
_GRAY = "#808080"


def generate_combined_pdf(report: CombinedReport) -> bytes:
    """Generate a PDF styled to follow the combined DOCX report."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=inch,
        rightMargin=inch,
        topMargin=inch,
        bottomMargin=inch,
        title=f"{report.project.get('name') or 'Project'} Combined Report",
        author="DefexHunter",
    )

    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="CoverTitle",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=26,
            leading=31,
            alignment=TA_CENTER,
            textColor=colors.HexColor(_BLACK),
            spaceAfter=8,
        )
    )
    styles.add(
        ParagraphStyle(
            name="CoverSubtitle",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=18,
            leading=22,
            alignment=TA_CENTER,
            textColor=colors.HexColor(_BLACK),
            spaceAfter=18,
        )
    )
    styles.add(
        ParagraphStyle(
            name="HeadingOne",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=20,
            leading=24,
            alignment=TA_CENTER,
            textColor=colors.HexColor(_BLACK),
            spaceBefore=12,
            spaceAfter=6,
        )
    )
    styles.add(
        ParagraphStyle(
            name="HeadingTwo",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=17,
            alignment=TA_LEFT,
            textColor=colors.HexColor(_BLACK),
            spaceBefore=8,
            spaceAfter=4,
        )
    )
    styles.add(
        ParagraphStyle(
            name="BodyJustified",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=12,
            leading=14,
            alignment=TA_JUSTIFY,
            textColor=colors.HexColor(_BLACK),
            spaceAfter=0,
        )
    )
    styles.add(
        ParagraphStyle(
            name="BulletText",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=12,
            leading=14,
            alignment=TA_JUSTIFY,
            leftIndent=18,
            firstLineIndent=-10,
            textColor=colors.HexColor(_BLACK),
            spaceAfter=3,
        )
    )
    styles.add(
        ParagraphStyle(
            name="TableCell",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=12,
            textColor=colors.HexColor(_BLACK),
        )
    )
    styles.add(
        ParagraphStyle(
            name="TableHeader",
            parent=styles["TableCell"],
            fontName="Helvetica-Bold",
        )
    )
    styles.add(
        ParagraphStyle(
            name="FooterText",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=12,
            alignment=TA_CENTER,
            textColor=colors.HexColor(_GRAY),
        )
    )

    story: list[Any] = []
    project_name = report.project.get("name") or "Project"

    _build_cover(story, report, project_name, styles)
    story.append(PageBreak())

    for index, chapter in enumerate(report.chapters):
        story.append(Paragraph(_esc(f"Chapter {chapter.number}: {chapter.title}"), styles["HeadingOne"]))

        if chapter.summary:
            story.append(Paragraph(_esc(chapter.summary), styles["BodyJustified"]))
            story.append(Spacer(1, 12))

        if chapter.bullets:
            story.append(Paragraph(_esc(f"{chapter.number}.1 Key Findings"), styles["HeadingTwo"]))
            for bullet in chapter.bullets:
                story.append(Paragraph(f"&bull; {_esc(_trunc(str(bullet), 600))}", styles["BulletText"]))
            story.append(Spacer(1, 10))

        for table_index, table in enumerate(chapter.tables, start=2):
            story.append(Paragraph(_esc(f"{chapter.number}.{table_index} {table.title}"), styles["HeadingTwo"]))
            story.append(_data_table(table, styles))
            story.append(Spacer(1, 10))

        if index < len(report.chapters) - 1:
            story.append(PageBreak())

    document.build(story)
    return buffer.getvalue()


def _build_cover(story: list[Any], report: CombinedReport, project_name: str, styles) -> None:
    from reportlab.platypus import Paragraph, Spacer

    story.append(Paragraph(_esc(project_name), styles["CoverTitle"]))
    story.append(Paragraph("Comprehensive Quality &amp; Risk Report", styles["CoverSubtitle"]))

    story.append(
        _data_table(
            ReportTable(
                title="",
                columns=["field", "value"],
                rows=[
                    {"field": "Project", "value": report.project.get("name") or "-"},
                    {"field": "Repository", "value": report.project.get("repo_full_name") or "-"},
                    {"field": "Branch", "value": report.project.get("branch") or "-"},
                    {"field": "Commit", "value": short_commit(report.project.get("commit_sha"))},
                    {"field": "Generated", "value": fmt_dt(report.generated_at)},
                ],
            ),
            styles,
        )
    )
    story.append(Spacer(1, 14))

    story.append(Paragraph("About This Report", styles["HeadingTwo"]))
    story.append(
        Paragraph(
            "This document presents the results of an automated multi-method quality assessment "
            "of the project's source code. Three complementary analysis techniques were applied "
            "and their findings are combined into a single authoritative risk picture:",
            styles["BodyJustified"],
        )
    )
    story.append(Spacer(1, 10))

    for bullet in about_report_bullets():
        story.append(Paragraph(f"&bull; {_esc(bullet)}", styles["BulletText"]))
    story.append(Spacer(1, 14))

    story.append(Paragraph("Analysis Highlights", styles["HeadingTwo"]))
    summary_table = analysis_highlights_table(report)
    if summary_table:
        story.append(_data_table(summary_table, styles))
    else:
        for chapter in report.chapters:
            story.append(Paragraph(f"&bull; {_esc(f'Chapter {chapter.number}: {chapter.title}')}", styles["BulletText"]))

    story.append(Spacer(1, 18))
    story.append(Paragraph(_esc(f"Generated by DefexHunter - {fmt_dt(report.generated_at)}"), styles["FooterText"]))


def _data_table(report_table: ReportTable, styles):
    from reportlab.lib import colors
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    if not report_table.columns:
        return Spacer(1, 1)

    columns = report_table.columns
    rows = [[Paragraph(_esc(_label(column)), styles["TableHeader"]) for column in columns]]
    for row in report_table.rows:
        rows.append([
            _cell(row.get(column), styles)
            for column in columns
        ])

    table = Table(
        rows,
        colWidths=_column_widths(columns, 6.5 * inch),
        repeatRows=1,
        hAlign="LEFT",
    )
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(_HIGHLIGHT)),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor(_GRID)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for row_index in range(2, len(rows), 2):
        table_style.append(("BACKGROUND", (0, row_index), (-1, row_index), colors.HexColor(_ZEBRA)))
    table.setStyle(TableStyle(table_style))
    return table


def _cell(value: Any, styles):
    from reportlab.platypus import Paragraph

    text = _trunc(_stringify(value), 350)
    if text.startswith("http://") or text.startswith("https://"):
        safe_url = _esc(text)
        text = f'<link href="{safe_url}" color="{_LINK}">{_esc(_trunc(text, 80))}</link>'
    else:
        text = _esc(text)
    return Paragraph(text, styles["TableCell"])


def _column_widths(columns: list[str], total_width: float) -> list[float]:
    if len(columns) == 1:
        return [total_width]
    if len(columns) == 2:
        return [total_width * 0.32, total_width * 0.68]

    weights = []
    for column in columns:
        key = column.lower()
        if "path" in key or "interpretation" in key or "finding" in key or "action" in key:
            weights.append(2.0)
        else:
            weights.append(1.0)
    weight_total = sum(weights) or 1.0
    return [total_width * weight / weight_total for weight in weights]






def _stringify(value: Any) -> str:
    if isinstance(value, dict):
        return "; ".join(f"{_label(str(key))}: {val}" for key, val in value.items())
    if isinstance(value, list):
        return "; ".join(str(item) for item in value)
    if isinstance(value, (float, int)):
        return _format_number(value)
    return "" if value is None else str(value)


def _label(value: str) -> str:
    return value.replace("_", " ").replace("-", " ").title()


def _format_number(value: float | int, digits: int = 4) -> str:
    number = round(float(value), digits)
    return f"{number:.{digits}f}".rstrip("0").rstrip(".") or "0"




def _trunc(value: str, limit: int = 350) -> str:
    return value if len(value) <= limit else f"{value[:limit - 3]}..."


def _esc(value: Any) -> str:
    return escape(str(value), quote=True)
