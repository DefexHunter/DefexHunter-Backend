import io
import uuid
import zipfile

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

from .analyzer import analyze_requirements, segment_requirements
from .extractor import (
    extract_text_from_csv,
    extract_text_from_docx,
    extract_text_from_excel,
    extract_text_from_pdf,
)
from .schemas import AnalysisReport


SUPPORTED_REQUIREMENTS_FORMATS = ("pdf", "docx", "xlsx", "csv")


async def analyze_requirements_upload(
    *,
    file_name: str,
    content: bytes,
) -> AnalysisReport:
    if not content or len(content) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    file_ext = file_name.split(".")[-1].lower()
    if file_ext not in SUPPORTED_REQUIREMENTS_FORMATS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Unsupported file format. Supported: "
                f"{', '.join(SUPPORTED_REQUIREMENTS_FORMATS)}"
            ),
        )

    max_size_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
    if len(content) > max_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large. Max size: {settings.MAX_FILE_SIZE_MB}MB",
        )

    # 1. Enforce Binary Signatures and Structures
    if file_ext == "pdf":
        if not content.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid PDF file. The file signature does not match PDF format.",
            )
    elif file_ext in ("docx", "xlsx"):
        if not content.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid file structure. The file signature does not match zip/archive format required for .{file_ext}.",
            )
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                file_list = zf.namelist()
                if file_ext == "docx":
                    if "word/document.xml" not in file_list:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Invalid DOCX file structure. 'word/document.xml' is missing.",
                        )
                elif file_ext == "xlsx":
                    if "xl/workbook.xml" not in file_list:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Invalid XLSX file structure. 'xl/workbook.xml' is missing.",
                        )
        except zipfile.BadZipFile as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Corrupted or invalid zip container for .{file_ext} file.",
            ) from exc
    elif file_ext == "csv":
        try:
            decoded = content.decode("utf-8")
        except UnicodeDecodeError:
            try:
                decoded = content.decode("latin-1")
            except UnicodeDecodeError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid CSV file encoding. Must be UTF-8 or Latin-1 compatible.",
                ) from exc

        if "\x00" in decoded:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="CSV file contains invalid binary character (null byte).",
            )

    # 2. Extract Text
    if file_ext == "pdf":
        extracted_text = extract_text_from_pdf(content)
    elif file_ext == "docx":
        extracted_text = extract_text_from_docx(content)
    elif file_ext == "xlsx":
        extracted_text = extract_text_from_excel(content)
    else:
        extracted_text = extract_text_from_csv(content)

    # 3. Post-Extraction Validation
    if not extracted_text or not extracted_text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No readable text could be extracted from the file.",
        )

    return await analyze_requirements(extracted_text, file_name)


async def analyze_and_save_requirements_upload(
    *,
    db: AsyncSession,
    project_id: uuid.UUID,
    commit_sha: str,
    file_name: str,
    content: bytes,
) -> AnalysisReport:
    _ = (db, project_id, commit_sha)
    return await analyze_requirements_upload(
        file_name=file_name,
        content=content,
    )

__all__ = [
    "analyze_requirements",
    "analyze_and_save_requirements_upload",
    "segment_requirements",
    "analyze_requirements_upload",
    "extract_text_from_csv",
    "extract_text_from_docx",
    "extract_text_from_excel",
    "extract_text_from_pdf",
]
