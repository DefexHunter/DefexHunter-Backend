"""Diagram analysis public schemas."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from .models import (
    DiagramFormat,
    DiagramType,
    MetricsResponse,
    ValidationRequest,
    ValidationResponse,
    ValidationSummary,
    ViolationResponse,
)


class DiagramValidationResponse(BaseModel):
    detected_format: Optional[str] = None
    detected_type: Optional[str] = None
    detection_method: str
    detection_successful: bool
    validation_id: Optional[str] = None
    diagram_name: Optional[str] = None
    timestamp: Optional[datetime] = None
    summary: Optional[ValidationSummary] = None
    violations: Optional[list[ViolationResponse]] = None
    metrics: Optional[MetricsResponse] = None
    error: Optional[str] = None
    suggestion: Optional[str] = None


class DiagramValidationErrorDetail(BaseModel):
    """Error detail for diagram validation failures"""
    detected_format: Optional[str] = None
    detected_type: Optional[str] = None
    detection_method: str
    detection_successful: bool = False
    error: str
    suggestion: Optional[str] = None


class DiagramValidationErrorResponse(BaseModel):
    """Error response for diagram validation failures (FastAPI HTTPException format)"""
    detail: DiagramValidationErrorDetail


__all__ = [
    "DiagramValidationResponse",
    "DiagramValidationErrorDetail",
    "DiagramValidationErrorResponse",
    "DiagramFormat",
    "DiagramType",
    "MetricsResponse",
    "ValidationRequest",
    "ValidationResponse",
    "ValidationSummary",
    "ViolationResponse",
]
