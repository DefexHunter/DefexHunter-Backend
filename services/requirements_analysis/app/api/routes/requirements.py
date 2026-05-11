"""Requirements analysis API endpoints."""

import logging
from fastapi import APIRouter, File, UploadFile, HTTPException, status, Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from ...core.config import settings
from ...schemas.requirements import (
    AnalysisReport,
)
from ...logic.extractor import (
    extract_text_from_docx,
    extract_text_from_excel,
    extract_text_from_csv,
    extract_text_from_pdf,
)
from ...logic.analyzer import analyze_requirements

logger = logging.getLogger("requirements.routes")

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)



@router.post(
    "/analyze",
    response_model=AnalysisReport,
    summary="Analyze requirements document",
    status_code=status.HTTP_200_OK,
)
@limiter.limit(settings.RATE_LIMIT)
async def analyze_requirements_endpoint(
        request: Request,
        file: UploadFile = File(
            ...,
            description="Requirements document (PDF, DOCX, XLSX, CSV)",
        )
):
    """
    Upload a requirements document and return full analysis in one pass.
    """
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

    logger.info(f"Analyzing file: {file.filename} ({len(content)} bytes)")

    extracted_text = None

    try:
        if file_ext == "pdf":
            extracted_text = extract_text_from_pdf(content)
        elif file_ext == "docx":
            extracted_text = extract_text_from_docx(content)
        elif file_ext == "xlsx":
            extracted_text = extract_text_from_excel(content)
        elif file_ext == "csv":
            extracted_text = extract_text_from_csv(content)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"File extraction error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process file: {str(e)}",
        )

    try:
        result = await analyze_requirements(extracted_text, file.filename)
        return result
    except Exception as e:
        logger.error(f"Analysis error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"AI analysis failed: {str(e)}",
        )