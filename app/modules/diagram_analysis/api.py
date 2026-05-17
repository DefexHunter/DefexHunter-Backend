"""Diagram validation API routes."""

import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel

from app.core.config import settings

from .models import (
    DiagramFormat,
    DiagramType,
    MetricsResponse,
    RiskLevel,
    ValidationSummary,
    ViolationResponse,
)
from .parsers.parser_factory import ParserFactory
from .service import (
    DefectScorer,
    DiagramTypeDetector,
    FormatDetector,
    FuzzyRiskClassifier,
    ValidationEngine,
)

router = APIRouter(prefix="/diagram-validation", tags=["Diagram Validation"])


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


class SupportedFormatsResponse(BaseModel):
    formats: list[str]
    types: list[str]
    combinations: list[dict]


_validation_engine = None
_defect_scorer = None
_fuzzy_classifier = None
_format_detector = None
_type_detector = None


def get_validation_engine():
    global _validation_engine
    if _validation_engine is None:
        _validation_engine = ValidationEngine()
    return _validation_engine


def get_defect_scorer():
    global _defect_scorer
    if _defect_scorer is None:
        _defect_scorer = DefectScorer()
    return _defect_scorer


def get_fuzzy_classifier():
    global _fuzzy_classifier
    if _fuzzy_classifier is None:
        _fuzzy_classifier = FuzzyRiskClassifier()
    return _fuzzy_classifier


def get_format_detector():
    global _format_detector
    if _format_detector is None:
        _format_detector = FormatDetector()
    return _format_detector


def get_type_detector():
    global _type_detector
    if _type_detector is None:
        _type_detector = DiagramTypeDetector()
    return _type_detector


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
    detected_format = None
    detected_type = None
    detection_method = "manual" if (format or diagram_type) else "auto"

    try:
        if not diagram_file.filename:
            return DiagramValidationResponse(
                detected_format=None,
                detected_type=None,
                detection_method=detection_method,
                detection_successful=False,
                error="No file name provided",
                suggestion="Upload a valid .txt file containing diagram text",
            )

        if not diagram_file.filename.lower().endswith(".txt"):
            return DiagramValidationResponse(
                detected_format=None,
                detected_type=None,
                detection_method=detection_method,
                detection_successful=False,
                error=f"Invalid file type '{diagram_file.filename}'",
                suggestion="Please upload a .txt file containing diagram text",
            )

        raw_bytes = await diagram_file.read()
        try:
            diagram_content = raw_bytes.decode("utf-8", errors="strict").strip()
        except UnicodeDecodeError:
            return DiagramValidationResponse(
                detected_format=None,
                detected_type=None,
                detection_method=detection_method,
                detection_successful=False,
                error="File decode error",
                suggestion="Upload a UTF-8 encoded .txt file",
            )

        if len(diagram_content) < 10:
            return DiagramValidationResponse(
                detected_format=None,
                detected_type=None,
                detection_method=detection_method,
                detection_successful=False,
                error="Diagram content too short",
                suggestion="Ensure uploaded text has at least 10 characters",
            )

        if len(diagram_content) > 100000:
            return DiagramValidationResponse(
                detected_format=None,
                detected_type=None,
                detection_method=detection_method,
                detection_successful=False,
                error="Diagram content too large",
                suggestion="Limit uploaded diagram content to 100000 characters",
            )

        format_detector = get_format_detector()
        type_detector = get_type_detector()
        validation_engine = get_validation_engine()
        defect_scorer = get_defect_scorer()
        fuzzy_classifier = get_fuzzy_classifier()

        if format:
            detected_format = format.lower().strip()
            valid_formats = [DiagramFormat.PLANTUML.value, DiagramFormat.MERMAID.value, DiagramFormat.XMI.value]
            if detected_format not in valid_formats:
                return DiagramValidationResponse(
                    detected_format=detected_format,
                    detected_type=None,
                    detection_method="manual",
                    detection_successful=False,
                    error=f"Invalid format '{detected_format}'",
                    suggestion=f"Valid formats: {', '.join(valid_formats)}",
                )
        else:
            detected_format = format_detector.detect_format(diagram_content)
            if not detected_format:
                return DiagramValidationResponse(
                    detected_format=None,
                    detected_type=None,
                    detection_method="auto",
                    detection_successful=False,
                    error="Could not auto-detect diagram format",
                    suggestion="Please specify 'format' manually: 'plantuml', 'mermaid', or 'xmi'",
                )

        if diagram_type:
            detected_type = diagram_type.lower().strip()
            valid_types = [
                DiagramType.CLASS.value,
                DiagramType.SEQUENCE.value,
                DiagramType.ACTIVITY.value,
                DiagramType.USECASE.value,
            ]
            if detected_type not in valid_types:
                return DiagramValidationResponse(
                    detected_format=detected_format,
                    detected_type=detected_type,
                    detection_method="manual",
                    detection_successful=False,
                    error=f"Invalid diagram type '{detected_type}'",
                    suggestion=f"Valid types: {', '.join(valid_types)}",
                )
        else:
            detected_type = type_detector.detect_type(diagram_content, detected_format)
            if not detected_type:
                return DiagramValidationResponse(
                    detected_format=detected_format,
                    detected_type=None,
                    detection_method="auto" if not format else "partial",
                    detection_successful=False,
                    error="Could not auto-detect diagram type",
                    suggestion="Please specify 'diagram_type' manually: 'class', 'sequence', 'activity', or 'usecase'",
                )

        result = validation_engine.validate(
            content=diagram_content,
            diagram_type=detected_type,
            format=detected_format,
        )

        diagram = result["diagram"]
        violations = result["violations"]
        score_data = defect_scorer.calculate_score(violations)

        metrics = MetricsResponse(complexity_score=0.0)
        if detected_type == DiagramType.CLASS.value:
            metrics = MetricsResponse(**defect_scorer.calculate_complexity(diagram))

        risk_result = fuzzy_classifier.classify_risk(
            defect_score=score_data["total_score"],
            complexity_score=metrics.complexity_score,
        )
        risk_level_map = {
            "low": RiskLevel.LOW,
            "medium": RiskLevel.MEDIUM,
            "high": RiskLevel.HIGH,
        }
        risk_level = risk_level_map.get(str(risk_result.get("risk_level", "medium")).lower(), RiskLevel.MEDIUM)

        summary = ValidationSummary(
            total_violations=len(violations),
            high=score_data["severity_counts"]["high"],
            medium=score_data["severity_counts"]["medium"],
            low=score_data["severity_counts"]["low"],
            defect_score=float(score_data["total_score"]),
            risk_level=risk_level,
            risk_score=float(risk_result["risk_score"]),
            confidence=float(risk_result["confidence"]),
        )

        violation_responses = [
            ViolationResponse(
                id=item["id"],
                severity=item["severity"],
                category=item.get("category", "general"),
                element=item["element"],
                description=item.get("message", item.get("description", "")),
                suggestion=item.get("suggestion", item.get("recommendation")),
            )
            for item in violations
        ]

        return DiagramValidationResponse(
            detected_format=detected_format,
            detected_type=detected_type,
            detection_method=detection_method,
            detection_successful=True,
            validation_id=str(uuid.uuid4()),
            diagram_name=(diagram_name or diagram_file.filename),
            timestamp=datetime.now(),
            summary=summary,
            violations=violation_responses,
            metrics=metrics,
        )
    except Exception as exc:
        return DiagramValidationResponse(
            detected_format=detected_format,
            detected_type=detected_type,
            detection_method=detection_method,
            detection_successful=False,
            error=f"Validation error: {exc}",
            suggestion="Check uploaded file content and diagram syntax for the specified format",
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
