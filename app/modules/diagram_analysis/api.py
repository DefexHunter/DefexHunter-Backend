"""Diagram validation API routes."""

from typing import Optional

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel

from app.core.config import settings

from .parsers.parser_factory import ParserFactory
from .schemas import DiagramValidationResponse
from .service import (
    validate_diagram_upload,
)

router = APIRouter(prefix="/diagram-validation", tags=["Diagram Validation"])


class SupportedFormatsResponse(BaseModel):
    formats: list[str]
    types: list[str]
    combinations: list[dict]


@router.post("/validate", response_model=DiagramValidationResponse)
async def validate_diagram(
    diagram_file: UploadFile = File(..., description="UTF-8 text file containing diagram content"),
    diagram_name: Optional[str] = Form("diagram"),
    format: Optional[str] = Form(None, description="Diagram format: 'plantuml', 'mermaid', or 'xmi'"),
    diagram_type: Optional[str] = Form(
        None,
        description="Diagram type: 'class', 'sequence', 'activity', or 'usecase'",
    ),
):
    return await validate_diagram_upload(
        file_name=diagram_file.filename,
        content=await diagram_file.read(),
        diagram_name=diagram_name,
        format=format,
        diagram_type=diagram_type,
    )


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
