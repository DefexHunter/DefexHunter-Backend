"""File extraction helpers for textual analysis."""

import io
import logging

import pandas as pd
from docx import Document
from fastapi import HTTPException
from pypdf import PdfReader

logger = logging.getLogger(__name__)


def extract_text_from_docx(file_bytes: bytes) -> str:
    try:
        document = Document(io.BytesIO(file_bytes))
        lines: list[str] = []
        for paragraph in document.paragraphs:
            if paragraph.text.strip():
                lines.append(paragraph.text)

        for table in document.tables:
            for row in table.rows:
                lines.append(" | ".join(cell.text for cell in row.cells))

        return "\n".join(lines)
    except Exception as exc:
        logger.warning("DOCX extraction failed: %s", exc)
        raise HTTPException(status_code=400, detail="Invalid or unreadable DOCX file.") from exc


def extract_text_from_excel(file_bytes: bytes) -> str:
    try:
        workbook = pd.ExcelFile(io.BytesIO(file_bytes))
        lines: list[str] = []
        for sheet_name in workbook.sheet_names:
            dataframe = workbook.parse(sheet_name)
            lines.append(f"--- Sheet: {sheet_name} ---")
            lines.append(dataframe.to_markdown(index=False))
        return "\n".join(lines)
    except Exception as exc:
        logger.warning("XLSX extraction failed: %s", exc)
        raise HTTPException(status_code=400, detail="Invalid or unreadable XLSX file.") from exc


def extract_text_from_csv(file_bytes: bytes) -> str:
    try:
        dataframe = pd.read_csv(io.BytesIO(file_bytes))
        return dataframe.to_markdown(index=False)
    except Exception as exc:
        logger.warning("CSV extraction failed: %s", exc)
        raise HTTPException(status_code=400, detail="Invalid or unreadable CSV file.") from exc


def extract_text_from_pdf(file_bytes: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(file_bytes))
        pages: list[str] = []
        for page in reader.pages:
            text = page.extract_text() or ""
            if text.strip():
                pages.append(text)
        return "\n".join(pages)
    except Exception as exc:
        logger.warning("PDF extraction failed: %s", exc)
        raise HTTPException(status_code=400, detail="Invalid or unreadable PDF file.") from exc
