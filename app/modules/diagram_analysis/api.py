"""Diagram validation API routes."""

from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel

from app.core.config import settings

from .parsers.parser_factory import ParserFactory
from .schemas import DiagramValidationResponse, DiagramValidationErrorResponse
from .service import (
    validate_diagram_upload,
)

router = APIRouter(prefix="/diagram-validation", tags=["Diagram Validation"])


class SupportedFormatsResponse(BaseModel):
    formats: list[str]
    types: list[str]
    combinations: list[dict]


@router.post(
    "/validate",
    response_model=DiagramValidationResponse,
    responses={
        200: {"description": "Diagram validated successfully", "model": DiagramValidationResponse},
        400: {"description": "Bad request - invalid format, type, or syntax error", "model": DiagramValidationErrorResponse},
        422: {"description": "Unprocessable entity - file type, encoding, or size issue", "model": DiagramValidationErrorResponse},
        500: {"description": "Internal server error", "model": DiagramValidationErrorResponse},
    },
)
async def validate_diagram(
    diagram_file: UploadFile = File(..., description="UTF-8 text file containing diagram content"),
    diagram_name: Optional[str] = Form("diagram"),
    format: Optional[str] = Form(None, description="Diagram format: 'plantuml', 'mermaid', or 'xmi'"),
    diagram_type: Optional[str] = Form(
        None,
        description="Diagram type: 'class', 'sequence', 'activity', or 'usecase'",
    ),
):
    """
    Validate a diagram file and return validation results.
    
    Returns HTTP 200 with validation results if successful.
    Raises HTTPException with appropriate status code on errors:
    - 422: File type, encoding, or size issues
    - 400: Invalid format/type or syntax errors
    - 500: Unexpected system errors
    """
    result = await validate_diagram_upload(
        file_name=diagram_file.filename,
        content=await diagram_file.read(),
        diagram_name=diagram_name,
        format=format,
        diagram_type=diagram_type,
    )
    
    # If validation failed, raise HTTPException with appropriate status code
    if not result.detection_successful:
        # Determine appropriate status code based on error type
        status_code = status.HTTP_400_BAD_REQUEST  # Default
        
        error_msg = result.error or ""
        error_lower = error_msg.lower()
        
        # 422 Unprocessable Entity - File/encoding issues
        if any(keyword in error_lower for keyword in [
            "file type", "file name", "decode", "encoding",
            "too short", "too large", "utf-8"
        ]):
            status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
        
        # 400 Bad Request - Format/type/syntax issues
        elif any(keyword in error_lower for keyword in [
            "invalid format", "invalid diagram type", "invalid", "syntax",
            "could not", "auto-detect", "unsupported", "parse", "failed"
        ]):
            status_code = status.HTTP_400_BAD_REQUEST
        
        # 500 Internal Server Error - System errors
        elif any(keyword in error_lower for keyword in [
            "unexpected", "system error", "internal"
        ]):
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        
        raise HTTPException(
            status_code=status_code,
            detail={
                "detected_format": result.detected_format,
                "detected_type": result.detected_type,
                "detection_method": result.detection_method,
                "detection_successful": False,
                "error": result.error,
                "suggestion": result.suggestion,
            }
        )
    
    # Success - return 200 with validation results
    return result


@router.get("/supported", response_model=SupportedFormatsResponse)
async def get_supported_formats():
    return SupportedFormatsResponse(
        formats=ParserFactory.supported_formats(),
        types=ParserFactory.supported_types(),
        combinations=[
            {"diagram_type": diagram_type, "format": format_name}
            for diagram_type, format_name in ParserFactory.supported_combinations()
        ],
    )


@router.get("/health", tags=["Health"])
async def service_health():
    return {
        "status": "healthy",
        "service": "diagram-validation",
        "version": settings.VERSION,
    }
