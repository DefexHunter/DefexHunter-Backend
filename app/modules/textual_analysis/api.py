"""Textual analysis API routes."""

import logging

from fastapi import APIRouter, File, HTTPException, Request, UploadFile, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.modules.textual_analysis.schemas import AnalysisReport
from services.requirements_analysis.app.core.config import settings
from services.requirements_analysis.app.logic.analyzer import analyze_requirements
from services.requirements_analysis.app.logic.extractor import (
    extract_text_from_csv,
    extract_text_from_docx,
    extract_text_from_excel,
    extract_text_from_pdf,
)

logger = logging.getLogger("textual_analysis.api")

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)


@router.post(
    "/requirements/analyze",
    response_model=AnalysisReport,
    summary="Analyze a requirements document",
    status_code=status.HTTP_200_OK,
)
@limiter.limit(settings.RATE_LIMIT)
async def analyze_requirements_endpoint(
    request: Request,
    file: UploadFile = File(
        ...,
        description="Requirements document (PDF, DOCX, XLSX, CSV)",
    ),
):
    file_ext = file.filename.split(".")[-1].lower()
    supported_formats = ["pdf", "docx", "xlsx", "csv"]
    if file_ext not in supported_formats:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format. Supported: {', '.join(supported_formats)}",
        )

    content = await file.read()
    max_size_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
    if len(content) > max_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large. Max size: {settings.MAX_FILE_SIZE_MB}MB",
        )

    logger.info("Analyzing file: %s (%d bytes)", file.filename, len(content))

    try:
        if file_ext == "pdf":
            extracted_text = extract_text_from_pdf(content)
        elif file_ext == "docx":
            extracted_text = extract_text_from_docx(content)
        elif file_ext == "xlsx":
            extracted_text = extract_text_from_excel(content)
        else:
            extracted_text = extract_text_from_csv(content)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("File extraction error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process file: {exc}",
        )

    try:
        return await analyze_requirements(extracted_text, file.filename)
    except Exception as exc:
        logger.error("Analysis error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"AI analysis failed: {exc}",
        )
