"""File content extraction utilities."""

import io
import pandas as pd
from docx import Document
from fastapi import HTTPException
from pypdf import PdfReader


def extract_text_from_docx(file_bytes: bytes) -> str:
    """Extract text from DOCX file."""
    try:
        doc = Document(io.BytesIO(file_bytes))
        full_text = []

        # Extract paragraphs
        for para in doc.paragraphs:
            if para.text.strip():
                full_text.append(para.text)

        # Extract tables
        for table in doc.tables:
            for row in table.rows:
                row_text = [cell.text for cell in row.cells]
                full_text.append(" | ".join(row_text))

        return "\n".join(full_text)
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Error reading .docx: {str(e)}"
        )


def extract_text_from_excel(file_bytes: bytes) -> str:
    """Extract text from Excel file."""
    try:
        xl = pd.ExcelFile(io.BytesIO(file_bytes))
        text_output = []

        for sheet_name in xl.sheet_names:
            df = xl.parse(sheet_name)
            text_output.append(f"--- Sheet: {sheet_name} ---")
            text_output.append(df.to_markdown(index=False))

        return "\n".join(text_output)
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Error reading .xlsx: {str(e)}"
        )


def extract_text_from_csv(file_bytes: bytes) -> str:
    """Extract text from CSV file."""
    try:
        df = pd.read_csv(io.BytesIO(file_bytes))
        return df.to_markdown(index=False)
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Error reading .csv: {str(e)}"
        )


def extract_text_from_pdf(file_bytes: bytes) -> str:
    """Extract text from PDF file."""
    try:
        reader = PdfReader(io.BytesIO(file_bytes))
        pages_text = []
        for page in reader.pages:
            text = page.extract_text() or ""
            if text.strip():
                pages_text.append(text)
        return "\n".join(pages_text)
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Error reading .pdf: {str(e)}",
        )
