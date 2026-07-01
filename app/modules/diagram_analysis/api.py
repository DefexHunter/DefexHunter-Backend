"""Diagram validation API routes."""

from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel

from .parsers.parser_factory import ParserFactory
from .schemas import DiagramValidationResponse, DiagramValidationErrorResponse
from .service import (
    validate_diagram_upload,
)

router = APIRouter(prefix="/diagram-validation", tags=["Diagram Validation"])
MAX_DIAGRAM_BYTES = 400_000


class SupportedFormatsResponse(BaseModel):
    formats: list[str]
    types: list[str]
    combinations: list[dict]


def _determine_status_code_from_error(error_message: str) -> int:
    """
    Determine appropriate HTTP status code based on error message.
    
    Returns:
        - 422: File/encoding issues
        - 400: Format/type/syntax issues  
        - 500: System errors
    """
    error_lower = error_message.lower()
    
    # 422 Unprocessable Entity - File/encoding issues
    if any(keyword in error_lower for keyword in [
        "file type", "file name", "decode", "encoding",
        "too short", "too large", "utf-8"
    ]):
        return status.HTTP_422_UNPROCESSABLE_ENTITY
    
    # 400 Bad Request - Format/type/syntax issues
    elif any(keyword in error_lower for keyword in [
        "invalid format", "invalid diagram type", "invalid", "syntax",
        "could not", "auto-detect", "unsupported", "parse", "failed"
    ]):
        return status.HTTP_400_BAD_REQUEST
    
    # 500 Internal Server Error - System errors
    elif any(keyword in error_lower for keyword in [
        "unexpected", "system error", "internal"
    ]):
        return status.HTTP_500_INTERNAL_SERVER_ERROR
    
    # Default to 400 Bad Request
    return status.HTTP_400_BAD_REQUEST


def _raise_validation_error(result: DiagramValidationResponse) -> None:
    """
    Raise HTTPException with appropriate status code based on validation result.
    
    Args:
        result: DiagramValidationResponse with detection_successful=False
        
    Raises:
        HTTPException: With status code 400, 422, or 500
    """
    error_msg = result.error or "Validation failed"
    status_code = _determine_status_code_from_error(error_msg)
    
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


@router.post(
    "/validate",
    response_model=DiagramValidationResponse,
    responses={
        200: {"description": "Diagram validated successfully", "model": DiagramValidationResponse},
        400: {"description": "Bad request - invalid format, type, or syntax error", "model": DiagramValidationErrorResponse},
        413: {"description": "Uploaded diagram is too large"},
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
    - 413: Uploaded file is too large
    - 422: File type, encoding, or size issues
    - 400: Invalid format/type or syntax errors
    - 500: Unexpected system errors
    """
    content = await diagram_file.read(MAX_DIAGRAM_BYTES + 1)
    if len(content) > MAX_DIAGRAM_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Diagram file exceeds the 400000-byte limit.",
        )

    result = await validate_diagram_upload(
        file_name=diagram_file.filename,
        content=content,
        diagram_name=diagram_name,
        format=format,
        diagram_type=diagram_type,
    )
    
    # If validation failed, raise HTTPException with appropriate status code
    if not result.detection_successful:
        _raise_validation_error(result)
    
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
