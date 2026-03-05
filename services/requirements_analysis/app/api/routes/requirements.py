"""Requirements analysis API endpoints."""

import logging
from fastapi import APIRouter, File, UploadFile, HTTPException, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from ...core.config import settings
from ...schemas.requirements import ExtractionResponse
from ...logic.extractor import (
    extract_text_from_docx,
    extract_text_from_excel,
    extract_text_from_csv
)
from ...logic.analyzer import analyze_requirements

logger = logging.getLogger("requirements.routes")

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)


@router.post(
    "/analyze",
    response_model=ExtractionResponse,
    summary="Analyze requirements document",
    status_code=status.HTTP_200_OK
)
@limiter.limit(settings.RATE_LIMIT)
async def analyze_requirements_endpoint(
        file: UploadFile = File(
            ...,
            description="Requirements document (PDF, DOCX, XLSX, CSV)"
        )
):
    """
    Upload a requirements document for AI-powered analysis.

    **Supported formats:** PDF, DOCX, XLSX, CSV

    **Returns:**
    - Extracted requirements
    - Identified potential defects (ambiguity, untestability, inconsistencies)
    """
    # Validate file extension
    file_ext = file.filename.split(".")[-1].lower()
    supported_formats = ["pdf", "docx", "doc", "xlsx", "xls", "csv"]

    if file_ext not in supported_formats:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format. Supported: {', '.join(supported_formats)}"
        )

    # Read file content
    content = await file.read()

    # Validate file size
    max_size_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
    if len(content) > max_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large. Max size: {settings.MAX_FILE_SIZE_MB}MB"
        )

    logger.info(f"Processing file: {file.filename} ({len(content)} bytes)")

    # Extract text based on file type
    extracted_text = None
    mime_type = None

    try:
        if file_ext == "pdf":
            mime_type = "application/pdf"
            # For PDF, pass raw bytes to analyzer
            extracted_text = ""  # Gemini will handle PDF directly

        elif file_ext in ["docx", "doc"]:
            extracted_text = extract_text_from_docx(content)

        elif file_ext in ["xlsx", "xls"]:
            extracted_text = extract_text_from_excel(content)

        elif file_ext == "csv":
            extracted_text = extract_text_from_csv(content)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"File extraction error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process file: {str(e)}"
        )

    # Analyze with Gemini
    try:
        result = await analyze_requirements(
            extracted_text=extracted_text,
            file_name=file.filename,
            file_bytes=content if mime_type else None,
            mime_type=mime_type
        )

        logger.info(
            f"Analysis complete: {file.filename} - "
            f"{len(result.requirements)} requirements found"
        )

        return result

    except Exception as e:
        logger.error(f"Gemini analysis error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"AI analysis failed: {str(e)}"
        )