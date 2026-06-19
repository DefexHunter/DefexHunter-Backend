"""Public textual analysis service exports."""

import uuid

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
from . import repository
from .schemas import AnalysisReport


SUPPORTED_REQUIREMENTS_FORMATS = ("pdf", "docx", "xlsx", "csv")


async def analyze_requirements_upload(
    *,
    file_name: str,
    content: bytes,
) -> AnalysisReport:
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

    if file_ext == "pdf":
        extracted_text = extract_text_from_pdf(content)
    elif file_ext == "docx":
        extracted_text = extract_text_from_docx(content)
    elif file_ext == "xlsx":
        extracted_text = extract_text_from_excel(content)
    else:
        extracted_text = extract_text_from_csv(content)

    return await analyze_requirements(extracted_text, file_name)


async def analyze_and_save_requirements_upload(
    *,
    db: AsyncSession,
    project_id: uuid.UUID,
    commit_sha: str,
    file_name: str,
    content: bytes,
) -> AnalysisReport:
    try:
        result = await analyze_requirements_upload(
            file_name=file_name,
            content=content,
        )
    except Exception as exc:
        await repository.save_failed(
            db,
            project_id=project_id,
            commit_sha=commit_sha,
            file_name=file_name,
            error_message=str(getattr(exc, "detail", exc)),
        )
        await db.commit()
        raise

    await repository.save_success(
        db,
        project_id=project_id,
        commit_sha=commit_sha,
        file_name=file_name,
        result_json=result.model_dump(mode="json"),
    )
    await db.commit()
    return result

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
