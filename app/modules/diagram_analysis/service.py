"""App-owned diagram analysis services."""

import re
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Optional

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from . import repository
from .models import (
    DiagramFormat,
    DiagramType,
    MetricsResponse,
    ValidationSummary,
    ViolationResponse,
)
from .parsers.parser_factory import ParserFactory
from .validators.validator_factory import ValidatorFactory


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


_validation_engine = None
_defect_scorer = None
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


async def validate_diagram_upload(
    *,
    file_name: str | None,
    content: bytes,
    diagram_name: str | None = "diagram",
    format: str | None = None,
    diagram_type: str | None = None,
) -> DiagramValidationResponse:
    detected_format = None
    detected_type = None
    detection_method = "manual" if (format or diagram_type) else "auto"

    try:
        if not file_name:
            return DiagramValidationResponse(
                detected_format=None,
                detected_type=None,
                detection_method=detection_method,
                detection_successful=False,
                error="No file name provided",
                suggestion="Upload a valid .txt file containing diagram text",
            )

        if not file_name.lower().endswith(".txt"):
            return DiagramValidationResponse(
                detected_format=None,
                detected_type=None,
                detection_method=detection_method,
                detection_successful=False,
                error=f"Invalid file type '{file_name}'",
                suggestion="Please upload a .txt file containing diagram text",
            )

        try:
            diagram_content = content.decode("utf-8", errors="strict").strip()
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

        summary = ValidationSummary(
            total_violations=len(violations),
            high=score_data["severity_counts"]["high"],
            medium=score_data["severity_counts"]["medium"],
            low=score_data["severity_counts"]["low"],
            defect_score=float(score_data["total_score"]),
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
            diagram_name=(diagram_name or file_name),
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


async def validate_and_save_diagram_upload(
    *,
    db: AsyncSession,
    project_id: uuid.UUID,
    commit_sha: str,
    file_name: str | None,
    content: bytes,
    diagram_name: str | None,
    format: str | None,
    diagram_type: str | None,
) -> DiagramValidationResponse:
    response = await validate_diagram_upload(
        file_name=file_name,
        content=content,
        diagram_name=diagram_name,
        format=format,
        diagram_type=diagram_type,
    )
    saved_name = response.diagram_name or diagram_name or file_name or "diagram"

    if response.detection_successful:
        await repository.save_success(
            db,
            project_id=project_id,
            commit_sha=commit_sha,
            diagram_name=saved_name,
            diagram_type=response.detected_type,
            format=response.detected_format,
            result_json=response.model_dump(mode="json"),
        )
    else:
        await repository.save_failed(
            db,
            project_id=project_id,
            commit_sha=commit_sha,
            diagram_name=saved_name,
            diagram_type=response.detected_type,
            format=response.detected_format,
            error_message=response.error or "Diagram validation failed.",
        )
    await db.commit()
    return response


class FormatDetector:
    @staticmethod
    def detect_format(content: str) -> Optional[str]:
        content_stripped = content.strip()
        if FormatDetector._is_xmi(content_stripped):
            return DiagramFormat.XMI.value
        if FormatDetector._is_plantuml(content_stripped):
            return DiagramFormat.PLANTUML.value
        if FormatDetector._is_mermaid(content_stripped):
            return DiagramFormat.MERMAID.value
        return None

    @staticmethod
    def _is_xmi(content: str) -> bool:
        try:
            if not content.startswith("<?xml") and not content.startswith("<xmi:") and not content.startswith("<uml:"):
                return False
            root = ET.fromstring(content)
            namespaces = ["xmi", "uml", "XMI", "UML"]
            return any(ns in root.tag or any(ns in key for key in root.attrib.keys()) for ns in namespaces)
        except ET.ParseError:
            return False

    @staticmethod
    def _is_plantuml(content: str) -> bool:
        content_lower = content.lower()
        plantuml_start_tags = [
            "@startuml",
            "@startclass",
            "@startsequence",
            "@startactivity",
            "@startusecase",
        ]
        if any(pattern in content_lower for pattern in plantuml_start_tags):
            return True

        plantuml_weak_patterns = [
            r"\btitle\s+[^\n]+",
            r"\bparticipant\s+\w+",
            r"\bactor\s+\w+",
            r"<--",
            r"\balt\s+[^\n]+",
            r"\belse\s*$",
            r"\bend\s*$",
            r"\bactivate\s+\w+",
            r"\bdeactivate\s+\w+",
        ]

        has_mermaid_header = re.search(
            r"^\s*(sequenceDiagram|classDiagram|stateDiagram|flowchart|graph\s+)",
            content,
            re.MULTILINE | re.IGNORECASE,
        )
        if has_mermaid_header:
            return False

        plantuml_score = sum(
            1 for pattern in plantuml_weak_patterns if re.search(pattern, content, re.MULTILINE | re.IGNORECASE)
        )
        return plantuml_score >= 2

    @staticmethod
    def _is_mermaid(content: str) -> bool:
        mermaid_patterns = [
            r"^\s*classDiagram",
            r"^\s*sequenceDiagram",
            r"^\s*stateDiagram",
            r"^\s*flowchart",
            r"^\s*graph\s+(TD|TB|BT|RL|LR)",
        ]
        return any(re.search(pattern, content, re.MULTILINE | re.IGNORECASE) for pattern in mermaid_patterns)


class DiagramTypeDetector:
    @staticmethod
    def detect_type(content: str, format_type: Optional[str] = None) -> Optional[str]:
        if format_type == DiagramFormat.PLANTUML.value:
            return DiagramTypeDetector._detect_plantuml_type(content)
        if format_type == DiagramFormat.MERMAID.value:
            return DiagramTypeDetector._detect_mermaid_type(content)
        if format_type == DiagramFormat.XMI.value:
            return DiagramTypeDetector._detect_xmi_type(content)

        for detector in (
            DiagramTypeDetector._detect_plantuml_type,
            DiagramTypeDetector._detect_mermaid_type,
            DiagramTypeDetector._detect_xmi_type,
        ):
            result = detector(content)
            if result:
                return result
        return None

    @staticmethod
    def _detect_plantuml_type(content: str) -> Optional[str]:
        content_lower = content.lower()
        if "@startclass" in content_lower or "class " in content_lower:
            return DiagramType.CLASS.value
        if "@startsequence" in content_lower or ("participant" in content_lower and "->" in content):
            return DiagramType.SEQUENCE.value
        if "@startactivity" in content_lower or ("start" in content_lower and "stop" in content_lower):
            return DiagramType.ACTIVITY.value
        if "@startusecase" in content_lower or ("actor" in content_lower and "usecase" in content_lower):
            return DiagramType.USECASE.value
        class_patterns = [r"class\s+\w+", r"interface\s+\w+", r"abstract\s+class", r"\w+\s*:\s*\w+"]
        if any(re.search(pattern, content, re.IGNORECASE) for pattern in class_patterns):
            return DiagramType.CLASS.value
        if "->" in content or "-->" in content:
            return DiagramType.SEQUENCE.value
        return None

    @staticmethod
    def _detect_mermaid_type(content: str) -> Optional[str]:
        content_lower = content.lower().replace(" ", "")
        if "classdiagram" in content_lower:
            return DiagramType.CLASS.value
        if "sequencediagram" in content_lower:
            return DiagramType.SEQUENCE.value
        if "flowchart" in content_lower or re.search(r"graph\s+(td|tb|bt|rl|lr)", content_lower):
            return DiagramType.ACTIVITY.value
        if "statediagram" in content_lower:
            return DiagramType.ACTIVITY.value
        return None

    @staticmethod
    def _detect_xmi_type(content: str) -> Optional[str]:
        try:
            ET.fromstring(content)
            content_lower = content.lower()
            if "uml:class" in content_lower or "packagedelement" in content_lower:
                return DiagramType.CLASS.value
            if "uml:interaction" in content_lower or "message" in content_lower:
                return DiagramType.SEQUENCE.value
            if "uml:activity" in content_lower or "activitynode" in content_lower:
                return DiagramType.ACTIVITY.value
            if "uml:usecase" in content_lower or "actor" in content_lower:
                return DiagramType.USECASE.value
        except ET.ParseError:
            return None
        return None


class ValidationEngine:
    def __init__(self):
        self.parser_factory = ParserFactory()
        self.validator_factory = ValidatorFactory()

    def validate(self, content: str, diagram_type: str, format: str = "plantuml") -> dict:
        parser = self.parser_factory.create_parser(diagram_type, format)
        diagram = parser.parse(content)
        validators = self.validator_factory.create_validators(diagram_type)

        all_violations = []
        for validator in validators:
            all_violations.extend(validator.validate(diagram))

        for idx, violation in enumerate(all_violations, 1):
            violation["id"] = idx

        return {"diagram": diagram, "violations": all_violations}


class DefectScorer:
    SEVERITY_WEIGHTS = {"high": 3, "medium": 2, "low": 1}

    def calculate_score(self, violations: list[dict]) -> dict:
        total_score = 0
        severity_counts = {"high": 0, "medium": 0, "low": 0}
        violation_types: dict[str, int] = {}

        for violation in violations:
            severity = violation.get("severity", "low")
            violation_type = violation.get("category") or violation.get("type", "unknown")
            total_score += self.SEVERITY_WEIGHTS.get(severity, 1)
            if severity in severity_counts:
                severity_counts[severity] += 1
            violation_types[violation_type] = violation_types.get(violation_type, 0) + 1

        return {
            "total_score": total_score,
            "severity_counts": severity_counts,
            "violation_types": violation_types,
        }

    def calculate_complexity(self, diagram) -> dict:
        total_classes = len(getattr(diagram, "classes", []))
        total_relationships = len(getattr(diagram, "relationships", []))
        total_attributes = sum(len(getattr(item, "attributes", [])) for item in getattr(diagram, "classes", []))
        total_methods = sum(len(getattr(item, "methods", [])) for item in getattr(diagram, "classes", []))
        avg_methods_per_class = total_methods / total_classes if total_classes > 0 else 0
        complexity_score = (
            total_classes
            + (total_relationships * 0.5)
            + (total_methods * 0.1)
            + (total_attributes * 0.05)
        )

        return {
            "total_classes": total_classes,
            "total_relationships": total_relationships,
            "total_attributes": total_attributes,
            "total_methods": total_methods,
            "avg_methods_per_class": round(avg_methods_per_class, 2),
            "complexity_score": round(complexity_score, 2),
        }
