"""App-owned diagram analysis services."""

import re
import xml.etree.ElementTree as ET
from typing import Optional

import numpy as np
import skfuzzy as fuzz
from skfuzzy import control as ctrl

from .models import DiagramFormat, DiagramType
from .parsers.parser_factory import ParserFactory
from .validators.validator_factory import ValidatorFactory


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


class FuzzyRiskClassifier:
    def __init__(self):
        self._setup_fuzzy_system()

    def _setup_fuzzy_system(self):
        self.defect_score = ctrl.Antecedent(np.arange(0, 101, 1), "defect_score")
        self.complexity = ctrl.Antecedent(np.arange(0, 101, 1), "complexity")
        self.risk = ctrl.Consequent(np.arange(0, 101, 1), "risk")

        self.defect_score["low"] = fuzz.trimf(self.defect_score.universe, [0, 0, 15])
        self.defect_score["medium"] = fuzz.trimf(self.defect_score.universe, [10, 25, 40])
        self.defect_score["high"] = fuzz.trimf(self.defect_score.universe, [35, 100, 100])

        self.complexity["low"] = fuzz.trimf(self.complexity.universe, [0, 0, 20])
        self.complexity["medium"] = fuzz.trimf(self.complexity.universe, [15, 35, 55])
        self.complexity["high"] = fuzz.trimf(self.complexity.universe, [50, 100, 100])

        self.risk["low"] = fuzz.trimf(self.risk.universe, [0, 0, 35])
        self.risk["medium"] = fuzz.trimf(self.risk.universe, [25, 50, 75])
        self.risk["high"] = fuzz.trimf(self.risk.universe, [65, 100, 100])

        self.rules = [
            ctrl.Rule(self.defect_score["low"] & self.complexity["low"], self.risk["low"]),
            ctrl.Rule(self.defect_score["low"] & self.complexity["medium"], self.risk["low"]),
            ctrl.Rule(self.defect_score["low"] & self.complexity["high"], self.risk["medium"]),
            ctrl.Rule(self.defect_score["medium"] & self.complexity["low"], self.risk["low"]),
            ctrl.Rule(self.defect_score["medium"] & self.complexity["medium"], self.risk["medium"]),
            ctrl.Rule(self.defect_score["medium"] & self.complexity["high"], self.risk["high"]),
            ctrl.Rule(self.defect_score["high"] & self.complexity["low"], self.risk["medium"]),
            ctrl.Rule(self.defect_score["high"] & self.complexity["medium"], self.risk["high"]),
            ctrl.Rule(self.defect_score["high"] & self.complexity["high"], self.risk["high"]),
        ]
        self.risk_ctrl = ctrl.ControlSystem(self.rules)
        self.risk_simulator = ctrl.ControlSystemSimulation(self.risk_ctrl)

    def classify_risk(self, defect_score: float, complexity_score: float) -> dict:
        defect_score_normalized = min(defect_score, 100)
        complexity_score_normalized = min(complexity_score, 100)

        self.risk_simulator.input["defect_score"] = defect_score_normalized
        self.risk_simulator.input["complexity"] = complexity_score_normalized

        try:
            self.risk_simulator.compute()
            risk_value = self.risk_simulator.output["risk"]
        except Exception:
            risk_value = (defect_score_normalized + complexity_score_normalized) / 2

        if risk_value < 35:
            risk_level = "LOW"
            confidence = 0.85
        elif risk_value < 65:
            risk_level = "MEDIUM"
            confidence = 0.80
        else:
            risk_level = "HIGH"
            confidence = 0.90

        return {
            "risk_level": risk_level,
            "risk_score": round(risk_value, 2),
            "confidence": confidence,
            "reasoning": self._generate_reasoning(
                defect_score_normalized,
                complexity_score_normalized,
                risk_level,
            ),
        }

    def _generate_reasoning(self, defect_score: float, complexity: float, risk_level: str) -> str:
        if defect_score < 15:
            defect_level = "low defect score"
        elif defect_score < 35:
            defect_level = "moderate defect score"
        else:
            defect_level = "high defect score"

        if complexity < 20:
            complexity_level = "low complexity"
        elif complexity < 50:
            complexity_level = "moderate complexity"
        else:
            complexity_level = "high complexity"

        reasoning = (
            f"Risk classified as {risk_level} based on {defect_level} ({defect_score:.1f}) "
            f"and {complexity_level} ({complexity:.1f}). "
        )
        if risk_level == "HIGH":
            reasoning += "Immediate attention required. Review violations and refactor design."
        elif risk_level == "MEDIUM":
            reasoning += "Moderate risk detected. Consider addressing major violations."
        else:
            reasoning += "Diagram quality is acceptable. Minor improvements recommended."
        return reasoning
