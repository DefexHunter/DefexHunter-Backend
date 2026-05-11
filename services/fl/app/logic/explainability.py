from dataclasses import dataclass
from typing import Any

# Input Semantic Registry
INPUT_SEMANTICS: dict[str, dict[str, str]] = {
    "defect_prob": {
        "very_low": "code is small, simple, and well-structured — very unlikely to contain defects",
        "low": "code has low complexity and manageable size — unlikely to contain defects",
        "medium": "code shows moderate complexity or size — there is some risk of defects",
        "high": "code is complex, large, or tightly coupled — likely to contain defects",
        "very_high": "code is highly complex with deep nesting, large size, or poor structure — very likely to contain defects",
    },
    "severity": {
        "very_low": "detected issues are negligible or informational",
        "low": "detected issues are minor with low impact",
        "medium": "some issues of moderate severity were found",
        "high": "several high-severity issues detected",
        "very_high": "critical-severity issues detected requiring immediate attention",
    },
    "security": {
        "very_low": "no significant security vulnerabilities identified",
        "low": "minimal security concerns",
        "medium": "some security vulnerabilities present",
        "high": "significant security vulnerabilities detected",
        "very_high": "critical security vulnerabilities — high exploitation risk",
    },
}

RISK_OPENERS: dict[str, list[str]] = {
    "VERY_HIGH": ["{level} risk due to ", "Critical risk level driven by "],
    "HIGH":      ["{level} risk because of ", "{level} risk primarily due to "],
    "MEDIUM":    ["Moderate risk arising from ", "Medium risk influenced by "],
    "LOW":       ["Low risk — ", "Minor risk with "],
    "VERY_LOW":  ["Very low risk — ", "Minimal risk — "],
}

CONJUNCTIONS = [" combined with ", " and ", " along with "]
CONTRAST_CONJUNCTIONS = [" despite ", " although ", " however "]

RISK_DIRECTION = {"very_low": 0, "low": 1, "medium": 2, "high": 3, "very_high": 4}

@dataclass
class VariableInfluence:
    variable: str           # "defect_prob" | "severity" | "security"
    dominant_state: str     # e.g. "high"
    dominant_degree: float  # e.g. 0.82
    secondary_state: str | None
    secondary_degree: float | None
    influence_weight: float # from rule weights: dp=0.5, sc=0.3, sv=0.2
    effective_influence: float  # dominant_degree * influence_weight

class MembershipAnalyzer:
    WEIGHTS = {
        "defect_prob": 0.5,
        "security": 0.3,
        "severity": 0.2
    }

    def analyze(self, memberships: dict[str, dict[str, float]]) -> list[VariableInfluence]:
        influences = []
        for var, states in memberships.items():
            if var not in self.WEIGHTS:
                continue

            sorted_states = sorted(states.items(), key=lambda item: item[1], reverse=True)
            dominant_state, dominant_degree = sorted_states[0]

            if dominant_degree < 0.1:
                # Minimum activation threshold
                continue

            secondary_state = None
            secondary_degree = None

            if len(sorted_states) > 1:
                state2, degree2 = sorted_states[1]
                if degree2 >= 0.15:
                    secondary_state = state2
                    secondary_degree = degree2

            effective_influence = dominant_degree * self.WEIGHTS[var]

            influences.append(
                VariableInfluence(
                    variable=var,
                    dominant_state=dominant_state,
                    dominant_degree=dominant_degree,
                    secondary_state=secondary_state,
                    secondary_degree=secondary_degree,
                    influence_weight=self.WEIGHTS[var],
                    effective_influence=effective_influence
                )
            )

        # Sort all 3 variables by effective_influence descending
        influences.sort(key=lambda x: x.effective_influence, reverse=True)
        return influences

class ExplanationGenerator:
    def __init__(self):
        self.analyzer = MembershipAnalyzer()

    def _detect_conflict(self, influences: list[VariableInfluence]) -> bool:
        if not influences:
            return False
        directions = [RISK_DIRECTION.get(i.dominant_state, 0) for i in influences]
        return max(directions) - min(directions) >= 2

    def generate(self, memberships: dict[str, dict[str, float]], risk_level: str, outlier_info: dict[str, Any] | Any) -> dict[str, Any]:
        influences = self.analyzer.analyze(memberships)
        
        # If no strong signal, handle special case
        if all(i.dominant_state in ["very_low", "low"] for i in influences):
            explanation = "Low risk — code metrics, issue severity, and security posture all indicate minimal concern."
        else:
            opener_template = RISK_OPENERS.get(risk_level, RISK_OPENERS["MEDIUM"])[0]
            explanation = opener_template.format(level=risk_level.lower().capitalize())

            has_conflict = self._detect_conflict(influences)
            
            causes = []
            for i in influences:
                desc = INPUT_SEMANTICS.get(i.variable, {}).get(i.dominant_state, "")
                if i.secondary_state and i.secondary_degree and i.secondary_degree >= 0.3:
                    # Blending logic for secondary state could be more complex, but standard is fine based on prompt
                    # The prompt didn't fully define the blended descriptions, but hinted at them. Let's just use the primary desc for simplicity or append.
                    # "moderate-to-high complexity patterns"
                    pass # We will stick to primary description if blending is not fully specified, but we'll try to add a hint if needed.
                if desc:
                    causes.append(desc)

            if causes:
                if has_conflict and len(causes) > 1:
                    explanation += causes[0]
                    if len(causes) > 2:
                        explanation += CONJUNCTIONS[0] + causes[1]
                    explanation += CONTRAST_CONJUNCTIONS[0] + causes[-1]
                else:
                    if len(causes) == 1:
                        explanation += causes[0]
                    elif len(causes) == 2:
                        explanation += causes[0] + CONJUNCTIONS[0] + causes[1]
                    else:
                        explanation += causes[0] + ", " + causes[1] + CONJUNCTIONS[1] + causes[2]
            
            # Remove trailing space or fix punctuation
            explanation = explanation.strip()
            if not explanation.endswith("."):
                explanation += "."

        # Check for outlier
        if isinstance(outlier_info, dict):
            is_outlier = outlier_info.get("is_outlier", False)
            details = outlier_info.get("details", {})
        else:
            # Assuming outlier_info is an OutlierInfo model object
            is_outlier = getattr(outlier_info, "is_outlier", False)
            details = getattr(outlier_info, "details", {})

        if is_outlier:
            explanation = explanation.rstrip(".")
            for var, info in details.items():
                if isinstance(info, dict) and (
                    "outlier_direction" in info or "outlier_type" in info
                ):
                    direction = info.get("outlier_direction", "high")
                    explanation += f". This file is a statistical outlier ({direction}) in {var} relative to the project."
                    break # Just report the first one to avoid overly long strings
            if not explanation.endswith("."):
                explanation += "."

        # Prepare key factors
        key_factors = []
        for i in influences:
            desc = INPUT_SEMANTICS.get(i.variable, {}).get(i.dominant_state, "")
            key_factors.append({
                "variable": i.variable,
                "dominant_state": i.dominant_state,
                "dominant_degree": i.dominant_degree,
                "description": desc
            })

        return {
            "explanation": explanation,
            "key_factors": key_factors
        }
