"""Diagram validation API routes"""
from fastapi import APIRouter
from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime
import uuid

from services.diagram_validation.models.models import (
    ValidationSummary,
    ViolationResponse,
    MetricsResponse,
    RiskLevel,
    DiagramFormat,
    DiagramType
)
from services.diagram_validation.service.format_detector import FormatDetector
from services.diagram_validation.service.diagram_type_detector import DiagramTypeDetector
from services.diagram_validation.service.validation_engine import ValidationEngine
from services.diagram_validation.service.scoring.defect_scorer import DefectScorer
from services.diagram_validation.service.scoring.fuzzy_risk_classifier import FuzzyRiskClassifier
from services.diagram_validation.service.parsers.parser_factory import ParserFactory

# Create router with prefix for this service
router = APIRouter(prefix="/diagram-validation", tags=["Diagram Validation"])


# Request/Response Models
class DiagramValidationRequest(BaseModel):
    """Request model for diagram validation"""
    diagram_content: str = Field(
        ...,
        description="Raw diagram content",
        min_length=10,
        max_length=100000
    )
    diagram_name: Optional[str] = Field(
        "diagram",
        description="Optional diagram name",
        max_length=255
    )
    format: Optional[str] = Field(
        None,
        description="Diagram format: 'plantuml', 'mermaid', or 'xmi'",
        max_length=20
    )
    diagram_type: Optional[str] = Field(
        None,
        description="Diagram type: 'class', 'sequence', 'activity', or 'usecase'",
        max_length=20
    )


class DiagramValidationResponse(BaseModel):
    """Response model for diagram validation"""
    detected_format: Optional[str] = None
    detected_type: Optional[str] = None
    detection_method: str
    detection_successful: bool

    validation_id: Optional[str] = None
    diagram_name: Optional[str] = None
    timestamp: Optional[datetime] = None
    summary: Optional[ValidationSummary] = None
    violations: Optional[List[ViolationResponse]] = None
    metrics: Optional[MetricsResponse] = None

    error: Optional[str] = None
    suggestion: Optional[str] = None


class SupportedFormatsResponse(BaseModel):
    """Response model for supported formats"""
    formats: List[str]
    types: List[str]
    combinations: List[dict]


# Initialize service components (singleton pattern)
_validation_engine = None
_defect_scorer = None
_fuzzy_classifier = None
_format_detector = None
_type_detector = None


def get_validation_engine():
    """Get or create validation engine instance"""
    global _validation_engine
    if _validation_engine is None:
        _validation_engine = ValidationEngine()
    return _validation_engine


def get_defect_scorer():
    """Get or create defect scorer instance"""
    global _defect_scorer
    if _defect_scorer is None:
        _defect_scorer = DefectScorer()
    return _defect_scorer


def get_fuzzy_classifier():
    """Get or create fuzzy classifier instance"""
    global _fuzzy_classifier
    if _fuzzy_classifier is None:
        _fuzzy_classifier = FuzzyRiskClassifier()
    return _fuzzy_classifier


def get_format_detector():
    """Get or create format detector instance"""
    global _format_detector
    if _format_detector is None:
        _format_detector = FormatDetector()
    return _format_detector


def get_type_detector():
    """Get or create type detector instance"""
    global _type_detector
    if _type_detector is None:
        _type_detector = DiagramTypeDetector()
    return _type_detector


@router.post("/validate", response_model=DiagramValidationResponse)
async def validate_diagram(request: DiagramValidationRequest):
    """
    Validate a UML diagram with automatic format and type detection.

    - **diagram_content**: Raw diagram text content
    - **diagram_name**: Optional name for the diagram
    - **format**: Optional manual format specification (plantuml, mermaid, xmi)
    - **diagram_type**: Optional manual type specification (class, sequence, activity, usecase)

    If format or diagram_type are not provided, they will be auto-detected.
    """
    detected_format = None
    detected_type = None
    detection_method = "manual" if (request.format or request.diagram_type) else "auto"

    try:
        format_detector = get_format_detector()
        type_detector = get_type_detector()
        validation_engine = get_validation_engine()
        defect_scorer = get_defect_scorer()
        fuzzy_classifier = get_fuzzy_classifier()

        # Step 1: Determine format
        if request.format:
            detected_format = request.format.lower()
            valid_formats = [DiagramFormat.PLANTUML.value, DiagramFormat.MERMAID.value, DiagramFormat.XMI.value]
            if detected_format not in valid_formats:
                return DiagramValidationResponse(
                    detected_format=detected_format,
                    detected_type=None,
                    detection_method="manual",
                    detection_successful=False,
                    error=f"Invalid format '{detected_format}'",
                    suggestion=f"Valid formats: {', '.join(valid_formats)}"
                )
        else:
            detected_format = format_detector.detect_format(request.diagram_content)
            if not detected_format:
                return DiagramValidationResponse(
                    detected_format=None,
                    detected_type=None,
                    detection_method="auto",
                    detection_successful=False,
                    error="Could not auto-detect diagram format",
                    suggestion="Please specify 'format' manually: 'plantuml', 'mermaid', or 'xmi'"
                )

        # Step 2: Determine diagram type
        if request.diagram_type:
            detected_type = request.diagram_type.lower()
            valid_types = [DiagramType.CLASS.value, DiagramType.SEQUENCE.value,
                           DiagramType.ACTIVITY.value, DiagramType.USECASE.value]
            if detected_type not in valid_types:
                return DiagramValidationResponse(
                    detected_format=detected_format,
                    detected_type=detected_type,
                    detection_method="manual",
                    detection_successful=False,
                    error=f"Invalid diagram type '{detected_type}'",
                    suggestion=f"Valid types: {', '.join(valid_types)}"
                )
        else:
            detected_type = type_detector.detect_type(request.diagram_content, detected_format)
            if not detected_type:
                return DiagramValidationResponse(
                    detected_format=detected_format,
                    detected_type=None,
                    detection_method="auto" if not request.format else "partial",
                    detection_successful=False,
                    error="Could not auto-detect diagram type",
                    suggestion="Please specify 'diagram_type' manually: 'class', 'sequence', 'activity', or 'usecase'"
                )

        # Step 3: Validate diagram
        result = validation_engine.validate(
            content=request.diagram_content,
            diagram_type=detected_type,
            format=detected_format
        )

        diagram = result['diagram']
        violations = result['violations']

        # Step 4: Calculate metrics
        score_data = defect_scorer.calculate_score(violations)

        metrics = MetricsResponse(complexity_score=0.0)
        if detected_type == 'class':
            complexity_data = defect_scorer.calculate_complexity(diagram)
            metrics = MetricsResponse(**complexity_data)

        # Step 5: Risk assessment
        risk_result = fuzzy_classifier.classify_risk(
            defect_score=score_data['total_score'],
            complexity_score=metrics.complexity_score
        )

        risk_level_map = {
            'low': RiskLevel.LOW,
            'medium': RiskLevel.MEDIUM,
            'high': RiskLevel.HIGH
        }
        risk_level = risk_level_map.get(risk_result['risk_level'].lower(), RiskLevel.MEDIUM)

        # Step 6: Build summary
        summary = ValidationSummary(
            total_violations=len(violations),
            high=score_data['severity_counts']['high'],
            medium=score_data['severity_counts']['medium'],
            low=score_data['severity_counts']['low'],
            defect_score=float(score_data['total_score']),
            risk_level=risk_level,
            risk_score=risk_result['risk_score'],
            confidence=risk_result['confidence']
        )

        # Step 7: Convert violations
        violation_responses = [
            ViolationResponse(
                id=v['id'],
                severity=v['severity'],
                category=v.get('category', 'general'),
                element=v['element'],
                description=v.get('message', v.get('description', '')),
                suggestion=v.get('suggestion', v.get('recommendation'))
            ) for v in violations
        ]

        return DiagramValidationResponse(
            detected_format=detected_format,
            detected_type=detected_type,
            detection_method=detection_method,
            detection_successful=True,
            validation_id=str(uuid.uuid4()),
            diagram_name=request.diagram_name,
            timestamp=datetime.now(),
            summary=summary,
            violations=violation_responses,
            metrics=metrics
        )

    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        print(f"Validation error: {error_trace}")

        return DiagramValidationResponse(
            detected_format=detected_format,
            detected_type=detected_type,
            detection_method=detection_method,
            detection_successful=False,
            error=f"Validation error: {str(e)}",
            suggestion="Check diagram syntax for the specified format"
        )


@router.get("/supported", response_model=SupportedFormatsResponse)
async def get_supported_formats():
    """
    Get list of supported diagram formats, types, and their combinations.

    Returns all formats and diagram types supported by the validation service.
    """
    return SupportedFormatsResponse(
        formats=ParserFactory.supported_formats(),
        types=ParserFactory.supported_types(),
        combinations=[
            {"diagram_type": dt, "format": fmt}
            for dt, fmt in ParserFactory.supported_combinations()
        ]
    )


@router.get("/health", tags=["Health"])
async def service_health():
    """Health check for diagram validation service"""
    return {
        "status": "healthy",
        "service": "diagram-validation",
        "version": "1.0.0"
    }