"""App-owned diagram analysis services."""

import asyncio
import multiprocessing as mp
import queue
import re
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from .models import (
    DiagramFormat,
    DiagramType,
    MetricsResponse,
    ValidationSummary,
    ViolationResponse,
)
from .parsers.parser_factory import ParserFactory
from .parsers.mermaid.use_case_diagram_parser import (
    MERMAID_USE_CASE_HEADER_PATTERN,
)
from .schemas import DiagramValidationResponse
from .validators.validator_factory import ValidatorFactory


_validation_engine = None
_defect_scorer = None
_format_detector = None
_type_detector = None

DIAGRAM_ANALYSIS_TIMEOUT_SECONDS = 10


class DiagramAnalysisTimeoutError(ValueError):
    """Raised when diagram parsing or validation exceeds the configured timeout."""


def _run_validation_engine_child(
    content: str,
    diagram_type: str,
    format: str,
    result_queue,
) -> None:
    """Run expensive parsing and validation in a child process."""
    try:
        result = ValidationEngine().validate(
            content=content,
            diagram_type=diagram_type,
            format=format,
        )
        result_queue.put(("ok", result))
    except Exception as exc:
        result_queue.put(("error", exc.__class__.__name__, str(exc)))


def _validate_with_process_timeout(
    *,
    content: str,
    diagram_type: str,
    format: str,
    timeout_seconds: int = DIAGRAM_ANALYSIS_TIMEOUT_SECONDS,
) -> dict:
    """Run validation with a hard timeout so pathological diagrams cannot hang the API."""
    context = mp.get_context("spawn" if "spawn" in mp.get_all_start_methods() else None)
    result_queue = context.Queue(maxsize=1)
    process = context.Process(
        target=_run_validation_engine_child,
        args=(content, diagram_type, format, result_queue),
    )

    process.start()
    process.join(timeout_seconds)

    if process.is_alive():
        process.terminate()
        process.join(2)
        if process.is_alive():
            process.kill()
            process.join(2)
        raise DiagramAnalysisTimeoutError(
            f"Diagram analysis timed out after {timeout_seconds} seconds"
        )

    try:
        status, *payload = result_queue.get_nowait()
    except queue.Empty as exc:
        raise ValueError("Diagram analysis failed without returning a result") from exc
    finally:
        result_queue.close()
        result_queue.join_thread()

    if status == "ok":
        return payload[0]

    error_type, error_message = payload
    if error_type == "ValueError":
        raise ValueError(error_message)
    raise ValueError(f"{error_type}: {error_message}")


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

        # Validate and parse diagram
        try:
            result = await asyncio.to_thread(
                _validate_with_process_timeout,
                content=diagram_content,
                diagram_type=detected_type,
                format=detected_format,
            )
        except DiagramAnalysisTimeoutError as e:
            return DiagramValidationResponse(
                detected_format=detected_format,
                detected_type=detected_type,
                detection_method=detection_method,
                detection_successful=False,
                error=str(e),
                suggestion=(
                    "Simplify the diagram or split it into smaller diagrams before validation"
                ),
            )
        except ValueError as e:
            # Parser or validation setup errors with specific messages
            error_message = str(e)
            
            # Provide helpful suggestions based on error type
            suggestion = "Check your diagram syntax for errors"
            if "syntax" in error_message.lower():
                suggestion = f"Review {detected_format} syntax for {detected_type} diagrams"
            elif "unsupported" in error_message.lower():
                suggestion = f"The combination of {detected_type} and {detected_format} may not be supported"
            elif "line" in error_message.lower():
                suggestion = "Check the specific line mentioned in the error"
            
            return DiagramValidationResponse(
                detected_format=detected_format,
                detected_type=detected_type,
                detection_method=detection_method,
                detection_successful=False,
                error=error_message,
                suggestion=suggestion,
            )
        except Exception as e:
            # Unexpected parsing/validation errors
            return DiagramValidationResponse(
                detected_format=detected_format,
                detected_type=detected_type,
                detection_method=detection_method,
                detection_successful=False,
                error=f"Unexpected error during diagram parsing: {str(e)}",
                suggestion=f"Verify your {detected_format} {detected_type} diagram syntax is correct",
            )

        diagram = result["diagram"]
        violations = result["violations"]
        
        # Calculate defect score with error handling
        try:
            score_data = defect_scorer.calculate_score(violations)
        except Exception:
            # Fallback to safe defaults if scoring fails
            score_data = {
                "total_score": 0,
                "severity_counts": {"high": 0, "medium": 0, "low": 0},
                "violation_types": {}
            }

        # Calculate metrics based on diagram type with error handling
        metrics = defect_scorer.calculate_metrics(diagram, detected_type)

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
    except UnicodeDecodeError as e:
        return DiagramValidationResponse(
            detected_format=detected_format,
            detected_type=detected_type,
            detection_method=detection_method,
            detection_successful=False,
            error="File encoding error",
            suggestion="Ensure the file is UTF-8 encoded text",
        )
    except ValueError as e:
        # Validation or parsing specific errors
        error_msg = str(e)
        return DiagramValidationResponse(
            detected_format=detected_format,
            detected_type=detected_type,
            detection_method=detection_method,
            detection_successful=False,
            error=error_msg,
            suggestion="Check your diagram syntax and structure",
        )
    except Exception as exc:
        # Truly unexpected errors - last resort
        error_msg = f"Unexpected system error: {type(exc).__name__}"
        return DiagramValidationResponse(
            detected_format=detected_format,
            detected_type=detected_type,
            detection_method=detection_method,
            detection_successful=False,
            error=error_msg,
            suggestion="Please try again or contact support if the issue persists",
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
    _ = (db, project_id, commit_sha)
    return await validate_diagram_upload(
        file_name=file_name,
        content=content,
        diagram_name=diagram_name,
        format=format,
        diagram_type=diagram_type,
    )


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
        """Check if content is XMI format with safe XML parsing"""
        try:
            if not content.startswith("<?xml") and not content.startswith("<xmi:") and not content.startswith("<uml:"):
                return False
            
            # Limit XML parsing to reasonable size to prevent issues
            if len(content) > 500000:  # 500KB limit for XML parsing
                return False

            # Basic protection against XML entity expansion (billion laughs)
            content_lower = content.lower()
            if "<!doctype" in content_lower or "<!entity" in content_lower:
                return False

            root = ET.fromstring(content)
            namespaces = ["xmi", "uml", "XMI", "UML"]
            return any(ns in root.tag or any(ns in key for key in root.attrib.keys()) for ns in namespaces)
        except (ET.ParseError, UnicodeDecodeError, MemoryError):
            # XML parsing failed - not valid XMI
            return False
        except Exception:
            # Any other unexpected error - assume not XMI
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
        ) or re.search(
            MERMAID_USE_CASE_HEADER_PATTERN,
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
            MERMAID_USE_CASE_HEADER_PATTERN,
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
        if re.search(
            MERMAID_USE_CASE_HEADER_PATTERN,
            content,
            re.MULTILINE | re.IGNORECASE,
        ):
            return DiagramType.USECASE.value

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
        """Detect diagram type from XMI content with safe parsing"""
        try:
            # Limit XML parsing to reasonable size
            if len(content) > 500000:  # 500KB limit
                return None

            # Basic protection against XML entity expansion (billion laughs)
            content_lower = content.lower()
            if "<!doctype" in content_lower or "<!entity" in content_lower:
                return None

            ET.fromstring(content)
            if "uml:class" in content_lower or "packagedelement" in content_lower:
                return DiagramType.CLASS.value
            if "uml:interaction" in content_lower or "message" in content_lower:
                return DiagramType.SEQUENCE.value
            if "uml:activity" in content_lower or "activitynode" in content_lower:
                return DiagramType.ACTIVITY.value
            if "uml:usecase" in content_lower or "actor" in content_lower:
                return DiagramType.USECASE.value
        except (ET.ParseError, UnicodeDecodeError, MemoryError):
            # XML parsing failed
            return None
        except Exception:
            # Any other error
            return None
        return None


class ValidationEngine:
    def __init__(self):
        self.parser_factory = ParserFactory()
        self.validator_factory = ValidatorFactory()

    def validate(self, content: str, diagram_type: str, format: str = "plantuml") -> dict:
        """
        Validate diagram content and return diagram object with violations.
        
        Raises:
            ValueError: If parser creation fails or diagram cannot be parsed
            Exception: For unexpected errors during validation
        """
        # Create parser with error handling
        try:
            parser = self.parser_factory.create_parser(diagram_type, format)
        except ValueError as e:
            raise ValueError(
                f"Unsupported diagram combination: {diagram_type} with {format} format. "
                f"Error: {str(e)}"
            )
        except Exception as e:
            raise ValueError(f"Failed to create parser: {str(e)}")

        # Parse diagram with enhanced error handling
        try:
            diagram = parser.parse(content)
        except ValueError as e:
            # Parser-specific errors (already have good messages)
            error_msg = str(e)
            if "Failed to parse" in error_msg:
                raise ValueError(error_msg)
            else:
                raise ValueError(f"Invalid {diagram_type} diagram syntax: {error_msg}")
        except Exception as e:
            # Catch Lark and other parsing errors
            error_type = type(e).__name__
            error_msg = str(e)
            
            # Try to extract line/column info if available
            line_info = ""
            if hasattr(e, 'line') and hasattr(e, 'column'):
                line_info = f" at line {e.line}, column {e.column}"
            
            raise ValueError(
                f"Failed to parse {diagram_type} diagram ({format} format){line_info}. "
                f"Error: {error_msg}"
            )

        # Create validators
        try:
            validators = self.validator_factory.create_validators(diagram_type)
        except Exception as e:
            # If validator creation fails, log but continue with empty violations
            validators = []

        # Run validators with isolation (one failure doesn't stop others)
        all_violations = []
        for validator in validators:
            try:
                violations = validator.validate(diagram)
                all_violations.extend(violations)
            except Exception as e:
                # Log validator failure but continue with others
                validator_name = validator.__class__.__name__
                # Add a violation to inform user about validator failure
                all_violations.append({
                    "severity": "low",
                    "category": "system",
                    "element": "validation",
                    "description": f"Validator '{validator_name}' encountered an error and was skipped",
                    "suggestion": "This may result in some quality checks being missed"
                })

        # Assign IDs to violations
        for idx, violation in enumerate(all_violations, 1):
            violation["id"] = idx

        return {"diagram": diagram, "violations": all_violations}


class DefectScorer:
    SEVERITY_WEIGHTS = {"high": 3, "medium": 2, "low": 1}

    def calculate_score(self, violations: list[dict]) -> dict:
        """Calculate defect score from violations with error handling"""
        try:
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
        except Exception:
            # Return safe defaults if scoring fails
            return {
                "total_score": 0,
                "severity_counts": {"high": 0, "medium": 0, "low": 0},
                "violation_types": {},
            }

    def calculate_metrics(self, diagram, diagram_type: str) -> MetricsResponse:
        """
        Calculate metrics based on diagram type.
        Returns MetricsResponse with zeros if calculation fails.
        """
        try:
            if diagram_type == DiagramType.CLASS.value:
                return MetricsResponse(**self._calculate_class_metrics(diagram))
            elif diagram_type == DiagramType.ACTIVITY.value:
                return MetricsResponse(**self._calculate_activity_metrics(diagram))
            elif diagram_type == DiagramType.SEQUENCE.value:
                return MetricsResponse(**self._calculate_sequence_metrics(diagram))
            elif diagram_type == DiagramType.USECASE.value:
                return MetricsResponse(**self._calculate_usecase_metrics(diagram))
            else:
                return MetricsResponse(complexity_score=0.0)
        except Exception as e:
            # If metrics calculation fails, return zeros rather than crashing
            return MetricsResponse(complexity_score=0.0)

    def _calculate_class_metrics(self, diagram) -> dict:
        """Calculate metrics for class diagrams with error handling"""
        try:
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
        except Exception:
            # Return safe defaults if calculation fails
            return {
                "total_classes": 0,
                "total_relationships": 0,
                "total_attributes": 0,
                "total_methods": 0,
                "avg_methods_per_class": 0.0,
                "complexity_score": 0.0,
            }

    def _calculate_activity_metrics(self, diagram) -> dict:
        """Calculate metrics for activity diagrams with error handling"""
        try:
            from .diagram_defs.activity_diagram_schema import NodeType
            
            nodes = getattr(diagram, "nodes", [])
            flows = getattr(diagram, "flows", [])
            
            total_nodes = len(nodes)
            total_actions = sum(1 for n in nodes if getattr(n, "node_type", None) == NodeType.ACTION)
            total_decisions = sum(1 for n in nodes if getattr(n, "node_type", None) == NodeType.DECISION)
            total_forks = sum(1 for n in nodes if getattr(n, "node_type", None) == NodeType.FORK)
            total_joins = sum(1 for n in nodes if getattr(n, "node_type", None) == NodeType.JOIN)
            
            # Calculate cyclomatic complexity: M = E - N + 2P
            # E = edges (flows), N = nodes, P = connected components (typically 1)
            # Simplified: M = number of decision points + 1
            cyclomatic_complexity = total_decisions + 1
            
            # Complexity score based on structure
            complexity_score = (
                total_actions * 1.0
                + total_decisions * 2.0
                + total_forks * 1.5
                + total_joins * 1.5
                + len(flows) * 0.5
            )

            return {
                "total_nodes": total_nodes,
                "total_actions": total_actions,
                "total_decisions": total_decisions,
                "total_forks": total_forks,
                "total_joins": total_joins,
                "cyclomatic_complexity": cyclomatic_complexity,
                "complexity_score": round(complexity_score, 2),
            }
        except Exception:
            # Return safe defaults if calculation fails
            return {
                "total_nodes": 0,
                "total_actions": 0,
                "total_decisions": 0,
                "total_forks": 0,
                "total_joins": 0,
                "cyclomatic_complexity": 0,
                "complexity_score": 0.0,
            }

    def _calculate_sequence_metrics(self, diagram) -> dict:
        """Calculate metrics for sequence diagrams with error handling"""
        try:
            participants = getattr(diagram, "participants", [])
            messages = getattr(diagram, "messages", [])
            activations = getattr(diagram, "activations", [])
            fragments = getattr(diagram, "fragments", [])
            
            total_participants = len(participants)
            total_messages = len(messages)
            total_activations = len(activations)
            total_fragments = len(fragments)
            
            # Complexity based on interactions
            complexity_score = (
                total_participants * 1.0
                + total_messages * 0.5
                + total_fragments * 2.0
                + total_activations * 0.3
            )

            return {
                "total_nodes": total_participants,
                "complexity_score": round(complexity_score, 2),
            }
        except Exception:
            # Return safe defaults if calculation fails
            return {
                "total_nodes": 0,
                "complexity_score": 0.0,
            }

    def _calculate_usecase_metrics(self, diagram) -> dict:
        """Calculate metrics for use case diagrams with error handling"""
        try:
            actors = getattr(diagram, "actors", [])
            use_cases = getattr(diagram, "use_cases", [])
            relationships = getattr(diagram, "relationships", [])
            
            total_actors = len(actors)
            total_use_cases = len(use_cases)
            total_relationships = len(relationships)
            
            # Complexity based on interactions
            complexity_score = (
                total_actors * 1.0
                + total_use_cases * 2.0
                + total_relationships * 0.5
            )

            return {
                "total_actors": total_actors,
                "total_use_cases": total_use_cases,
                "complexity_score": round(complexity_score, 2),
            }
        except Exception:
            # Return safe defaults if calculation fails
            return {
                "total_actors": 0,
                "total_use_cases": 0,
                "complexity_score": 0.0,
            }

    def calculate_complexity(self, diagram) -> dict:
        """Legacy method for backward compatibility - use calculate_metrics instead"""
        return self._calculate_class_metrics(diagram)
