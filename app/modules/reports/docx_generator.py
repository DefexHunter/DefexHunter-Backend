"""DOCX generation for analysis reports and the combined project report.


  - Calibri, 1-inch margins, black headings, justified body text
  - Heading 1  → Bold, black, 20 pt, CENTER aligned, "Chapter N: Title"
  - Heading 2  → Bold, black, 14 pt, left-aligned, numbered "N.M Title"
  - Normal     → Calibri 12 pt, justified, single spacing, 0 space-after
  - List Bullet→ Calibri 12 pt, justified, indented
  - Tables     → Normal Table style; last (value) column shaded #BDD6EE + bold
"""

import re
from io import BytesIO
from typing import Any

from app.modules.reports.schemas import AnalysisReport, CombinedReport, ReportTable

# ── Palette ──────────────────────────────────────────────────────────────────
_HIGHLIGHT_HEX = "BDD6EE"          # light blue — reference table highlight column
_HIGHLIGHT_RGB  = (189, 214, 238)
_HEADER_RGB     = (189, 214, 238)  # same colour for the Grid header row
_ZEBRA_RGB      = (242, 247, 255)  # very light alternate rows
_BLACK          = (0, 0, 0)
_GRAY           = (128, 128, 128)


# ─────────────────────────────────────────────────────────────────────────────
# Public entry points
# ─────────────────────────────────────────────────────────────────────────────

def generate_docx(report: AnalysisReport) -> bytes:
    """Generate a DOCX for a single-analysis report (existing behaviour)."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    document = Document()
    section = document.sections[0]
    section.top_margin    = Inches(1.0)
    section.bottom_margin = Inches(1.0)
    section.left_margin   = Inches(1.0)
    section.right_margin  = Inches(1.0)

    _apply_base_styles(document)

    title = document.add_heading(
        f"{report.project.get('name', 'Project')} — {report.analysis_label} Report",
        level=0,
    )
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    _add_plain_kv_table(document, {
        "Analysis Type": report.analysis_label,
        "Status":        report.status,
        "Repository":    report.project.get("repo_full_name"),
        "Branch":        report.project.get("branch"),
        "Commit":        _short_commit(report.project.get("commit_sha")),
        "Generated":     report.generated_at.strftime("%Y-%m-%d %H:%M UTC"),
    })

    for index, chapter in enumerate(report.chapters):
        if chapter.title == "Executive Summary" and index > 0:
            continue
        if chapter.title == "Appendix":
            document.add_page_break()
        _h1(document, f"Chapter {chapter.number}: {chapter.title}")
        if chapter.summary:
            _justified_para(document, chapter.summary)
        for bullet in chapter.bullets:
            _bullet(document, str(bullet))
        for note in chapter.notes:
            p = _justified_para(document, str(note))
            p.runs[0].italic = True
        for table in chapter.tables:
            _h2(document, table.title)
            _add_data_table(document, table)

    buf = BytesIO()
    document.save(buf)
    return buf.getvalue()


def generate_combined_docx(report: CombinedReport) -> bytes:
    """Generate a combined 4-chapter DOCX styled like the reference document."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    document = Document()

    # ── Page setup — 1-inch margins exactly as in reference ──────────────────
    section = document.sections[0]
    section.page_width    = Inches(8.5)
    section.page_height   = Inches(11.0)
    section.top_margin    = Inches(1.0)
    section.bottom_margin = Inches(1.0)
    section.left_margin   = Inches(1.0)
    section.right_margin  = Inches(1.0)
    section.header_distance = Inches(0.5)
    section.footer_distance = Inches(0.5)

    _apply_base_styles(document)

    project_name = report.project.get("name") or "Project"

    # ── Cover page ────────────────────────────────────────────────────────────
    _build_cover(document, report, project_name)
    document.add_page_break()

    # ── Chapters ──────────────────────────────────────────────────────────────
    for chapter in report.chapters:
        # Chapter heading — centered, bold, black — exactly like reference
        _h1(document, f"Chapter {chapter.number}: {chapter.title}")

        # Chapter intro / summary paragraph
        if chapter.summary:
            _justified_para(document, chapter.summary)
            document.add_paragraph()

        # Bullets as a numbered sub-section
        if chapter.bullets:
            _h2(document, f"{chapter.number}.1 Key Findings")
            for bullet in chapter.bullets:
                _bullet(document, _trunc(str(bullet), 600))
            document.add_paragraph()

        # Tables as numbered sub-sections
        for tbl_idx, tbl in enumerate(chapter.tables, start=2):
            _h2(document, f"{chapter.number}.{tbl_idx} {tbl.title}")
            _add_data_table(document, tbl)
            document.add_paragraph()

        # Page break between chapters (not after the last)
        if chapter.number < len(report.chapters):
            document.add_page_break()

    buf = BytesIO()
    document.save(buf)
    return buf.getvalue()


# ─────────────────────────────────────────────────────────────────────────────
# Document base style setup
# ─────────────────────────────────────────────────────────────────────────────

def _apply_base_styles(document) -> None:
    """Apply Calibri + black headings + justified body — matches the reference."""
    from docx.enum.text import WD_LINE_SPACING, WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    styles = document.styles

    # Normal — Calibri 12pt, single spacing, no space-after, justified
    normal = styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(12)
    pf = normal.paragraph_format
    pf.space_after  = Pt(0)
    pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    # Heading 1 — Calibri, 20pt, bold, black, centered
    h1 = styles["Heading 1"]
    h1.font.name  = "Calibri"
    h1.font.size  = Pt(20)
    h1.font.bold  = True
    h1.font.color.rgb = RGBColor(0, 0, 0)
    h1.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    h1.paragraph_format.space_before = Pt(12)
    h1.paragraph_format.space_after  = Pt(6)

    # Heading 2 — Calibri, 14pt, bold, black, left
    h2 = styles["Heading 2"]
    h2.font.name  = "Calibri"
    h2.font.size  = Pt(14)
    h2.font.bold  = True
    h2.font.color.rgb = RGBColor(0, 0, 0)
    h2.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    h2.paragraph_format.space_before = Pt(8)
    h2.paragraph_format.space_after  = Pt(4)

    # Heading 3 — Calibri, 12pt, bold, black
    h3 = styles["Heading 3"]
    h3.font.name  = "Calibri"
    h3.font.size  = Pt(12)
    h3.font.bold  = True
    h3.font.color.rgb = RGBColor(0, 0, 0)
    h3.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    h3.paragraph_format.space_before = Pt(6)
    h3.paragraph_format.space_after  = Pt(2)

    # List Bullet / List Paragraph — justified, Calibri 12pt
    for style_name in ("List Bullet", "List Paragraph"):
        try:
            ls = styles[style_name]
            ls.font.name = "Calibri"
            ls.font.size = Pt(12)
            ls.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            ls.paragraph_format.space_after = Pt(0)
        except KeyError:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# Cover page
# ─────────────────────────────────────────────────────────────────────────────

def _build_cover(document, report: CombinedReport, project_name: str) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    # ── Main project title (26pt, bold, centered) ─────────────────────────────
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(project_name)
    run.font.name = "Calibri"
    run.font.size = Pt(26)
    run.font.bold = True

    # ── Subtitle ──────────────────────────────────────────────────────────────
    p2 = document.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r2 = p2.add_run("Comprehensive Quality & Risk Report")
    r2.font.name = "Calibri"
    r2.font.size = Pt(18)

    document.add_paragraph()

    # ── Project details table ─────────────────────────────────────────────────
    _add_data_table(
        document,
        ReportTable(
            title="",
            columns=["field", "value"],
            rows=[
                {"field": "Project",    "value": report.project.get("name") or "—"},
                {"field": "Repository", "value": report.project.get("repo_full_name") or "—"},
                {"field": "Branch",     "value": report.project.get("branch") or "—"},
                {"field": "Commit",     "value": _short_commit(report.project.get("commit_sha"))},
                {"field": "Generated",  "value": _fmt_dt(report.generated_at)},
            ],
        ),
    )

    document.add_paragraph()

    # ── Report purpose block ──────────────────────────────────────────────────
    _h2_cover(document, "About This Report")
    _justified_para(
        document,
        "This document presents the results of an automated multi-method quality assessment "
        "of the project's source code. Three complementary analysis techniques were applied "
        "and their findings are combined into a single authoritative risk picture:",
    )
    document.add_paragraph()

    _bullet(document,
        "Defect Prediction (Chapter 2) — A trained ensemble model (Random Forest, XGBoost, SVM) "
        "assigns each source file a defect probability based on code-complexity metrics such as "
        "cyclomatic complexity, Halstead volume, and lines of code."
    )
    _bullet(document,
        "Static Code Analysis (Chapter 3) — An automated scanner (CodeQL) inspects every file "
        "for known bug patterns, security vulnerabilities (mapped to CWE categories), and "
        "code-quality violations without executing the code."
    )
    _bullet(document,
        "Fuzzy Logic Risk Assessment (Chapter 4) — A fuzzy inference engine combines the ML defect "
        "probability and the SCA alert severity per file into a composite risk score (0–100), "
        "surfacing files that are risky from both perspectives."
    )

    document.add_paragraph()

    # ── Analysis highlights table ─────────────────────────────────────────────
    _h2_cover(document, "Analysis Highlights")

    # Pull headline rows from Ch1 Analysis Summary table if present
    ch1 = next((ch for ch in report.chapters if ch.number == 1), None)
    summary_tbl = None
    if ch1:
        summary_tbl = next(
            (t for t in ch1.tables if "summary" in t.title.lower() or "highlight" in t.title.lower()),
            None,
        )
    if summary_tbl:
        _add_data_table(document, summary_tbl)
    else:
        # fallback: just list chapter titles
        for ch in report.chapters:
            _bullet(document, f"Chapter {ch.number}: {ch.title}")


    # ── Footer line ───────────────────────────────────────────────────────────
    pf = document.add_paragraph()
    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rf = pf.add_run(f"Generated by DefexHunter  ·  {_fmt_dt(report.generated_at)}")
    rf.font.name = "Calibri"
    rf.font.size = Pt(10)
    rf.font.color.rgb = RGBColor(128, 128, 128)


# ─────────────────────────────────────────────────────────────────────────────
# Paragraph helpers
# ─────────────────────────────────────────────────────────────────────────────

def _h1(document, text: str):
    """Heading 1 — bold, black, centered, 'Chapter N: Title' format."""
    return document.add_heading(text, level=1)


def _h2(document, text: str):
    """Heading 2 — bold, black, left-aligned."""
    return document.add_heading(text, level=2)


def _justified_para(document, text: str):
    """Add a Calibri 12pt, justified, single-spaced paragraph."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    run = p.add_run(text)
    run.font.name = "Calibri"
    run.font.size = Pt(12)
    return p


def _bullet(document, text: str):
    """Add a List Paragraph bullet point — justified, Calibri 12pt."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt
    try:
        p = document.add_paragraph(style="List Bullet")
    except KeyError:
        p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if not p.runs:
        run = p.add_run(text)
    else:
        p.clear()
        run = p.add_run(text)
    run.font.name = "Calibri"
    run.font.size = Pt(12)
    return p


def _fmt_toc_row(row) -> None:
    from docx.shared import Pt
    for cell in row.cells:
        for para in cell.paragraphs:
            for run in para.runs:
                run.font.name = "Calibri"
                run.font.size = Pt(12)

def _h2_cover(document, text: str):
    """Heading 2 variant used on the cover page (no chapter number prefix)."""
    return document.add_heading(text, level=2)



def _add_data_table(document, report_table: ReportTable) -> None:
    """Add a styled Table Grid table with a shaded header and zebra-striped rows."""
    if not report_table.columns:
        return

    from docx.shared import Pt, RGBColor

    cols = report_table.columns
    col_count = len(cols)

    # ── Header row ────────────────────────────────────────────────────────────
    table = document.add_table(rows=1, cols=col_count)
    table.style = "Table Grid"

    header_row = table.rows[0]
    _shade_row(header_row, _HEADER_RGB)           # light-blue header
    for i, col in enumerate(cols):
        cell = header_row.cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(_label(col))
        run.font.name  = "Calibri"
        run.font.size  = Pt(10)
        run.font.bold  = True
        run.font.color.rgb = RGBColor(0, 0, 0)

    # ── Data rows — zebra stripe ──────────────────────────────────────────────
    _ZEBRA = (242, 247, 255)  # very light blue-grey alternate row
    for row_idx, row_data in enumerate(report_table.rows):
        tr = table.add_row()
        if row_idx % 2 == 1:
            _shade_row(tr, _ZEBRA)
        for i, col in enumerate(cols):
            cell = tr.cells[i]
            val  = row_data.get(col)
            text = _stringify(val)
            cell.text = ""
            para = cell.paragraphs[0]
            if text.startswith("http://") or text.startswith("https://"):
                _add_hyperlink(para, text, _trunc(text, 80))
            else:
                run = para.add_run(_trunc(text, 350))
                run.font.name = "Calibri"
                run.font.size = Pt(10)


def _add_kv_highlight_table(document, data: dict[str, Any]) -> None:
    """2-column key/value table; value column shaded BDD6EE + bold."""
    table = document.add_table(rows=0, cols=2)
    table.style = "Normal Table"
    from docx.shared import Pt
    for key, value in data.items():
        row = table.add_row()
        # Key cell
        row.cells[0].text = ""
        run_k = row.cells[0].paragraphs[0].add_run(str(key))
        run_k.font.name = "Calibri"
        run_k.font.size = Pt(12)
        # Value cell — highlighted
        row.cells[1].text = ""
        run_v = row.cells[1].paragraphs[0].add_run(_stringify(value))
        run_v.font.name = "Calibri"
        run_v.font.size = Pt(12)
        run_v.font.bold = True
        _shade_cell(row.cells[1], _HIGHLIGHT_HEX)


def _add_plain_kv_table(document, data: dict[str, Any]) -> None:
    """Simple 2-column key/value table for the single-analysis report."""
    table = document.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    table.rows[0].cells[0].text = "Field"
    table.rows[0].cells[1].text = "Value"
    _bold_row(table.rows[0])
    from docx.shared import Pt
    for key, value in data.items():
        row = table.add_row()
        row.cells[0].text = str(key)
        row.cells[1].text = _stringify(value)
        for cell in row.cells:
            for para in cell.paragraphs:
                for run in para.runs:
                    run.font.name = "Calibri"
                    run.font.size = Pt(10)


def _add_report_table(document, report_table: ReportTable) -> None:
    """Legacy single-analysis report table."""
    _add_data_table(document, report_table)


# ─────────────────────────────────────────────────────────────────────────────
# Low-level XML helpers
# ─────────────────────────────────────────────────────────────────────────────

def _shade_cell(cell, hex_color: str) -> None:
    """Apply a background fill colour to a single table cell."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    tc_pr = cell._tc.get_or_add_tcPr()
    # Remove existing shd if any
    existing = tc_pr.find(qn("w:shd"))
    if existing is not None:
        tc_pr.remove(existing)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"),   "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"),  hex_color.upper())
    tc_pr.append(shd)


def _shade_row(row, rgb: tuple[int, int, int]) -> None:
    hex_color = "{:02X}{:02X}{:02X}".format(*rgb)
    for cell in row.cells:
        _shade_cell(cell, hex_color)


def _bold_row(row) -> None:
    for cell in row.cells:
        for para in cell.paragraphs:
            for run in para.runs:
                run.font.bold = True


def _add_hyperlink(paragraph, url: str, text: str) -> None:
    """Insert a clickable hyperlink into an existing paragraph."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    part  = paragraph.part
    r_id  = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    new_run = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")

    color_elem = OxmlElement("w:color")
    color_elem.set(qn("w:val"), "1A56DB")
    rPr.append(color_elem)

    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    rPr.append(u)

    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "22")   # 11pt in half-points
    rPr.append(sz)

    new_run.append(rPr)
    t = OxmlElement("w:t")
    t.text = _trunc(text, 120)
    new_run.append(t)
    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)


# ─────────────────────────────────────────────────────────────────────────────
# String / format helpers
# ─────────────────────────────────────────────────────────────────────────────

def _stringify(value: Any) -> str:
    if isinstance(value, dict):
        return "; ".join(f"{_label(str(k))}: {v}" for k, v in value.items())
    if isinstance(value, list):
        return "; ".join(str(i) for i in value)
    if isinstance(value, float | int):
        return _format_number(value)
    return "" if value is None else str(value)


def _label(value: str) -> str:
    return value.replace("_", " ").replace("-", " ").title()


def _format_number(value: float | int, digits: int = 4) -> str:
    number = round(float(value), digits)
    return f"{number:.{digits}f}".rstrip("0").rstrip(".") or "0"


def _short_commit(value: Any) -> str:
    text = str(value or "")
    return text[:12] if text else "Unavailable"


def _trunc(value: str, limit: int = 350) -> str:
    return value if len(value) <= limit else f"{value[:limit - 3]}..."


def _fmt_dt(value) -> str:
    try:
        from datetime import timezone
        return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return str(value)
