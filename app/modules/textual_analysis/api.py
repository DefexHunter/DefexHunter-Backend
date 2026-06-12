"""Textual analysis API routes."""

import logging

from fastapi import APIRouter, File, HTTPException, Request, UploadFile, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings

from .analyzer import LLMResponseError, LLMTransientError, analyze_requirements
from .extractor import (
    extract_text_from_csv,
    extract_text_from_docx,
    extract_text_from_excel,
    extract_text_from_pdf,
)
from .schemas import AnalysisReport
from .service import analyze_requirements_upload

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
    content = await file.read()
    logger.info("Analyzing file: %s (%d bytes)", file.filename, len(content))

    try:
        return await analyze_requirements_upload(
            file_name=file.filename,
            content=content,
        )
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
    except LLMTransientError as exc:
        logger.warning("Transient AI analysis error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except LLMResponseError as exc:
        logger.error("AI analysis response error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )
    except Exception as exc:
        logger.exception("Analysis error")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="AI analysis failed due to an unexpected server error.",
        )
