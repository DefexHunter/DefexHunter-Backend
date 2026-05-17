"""Pydantic schemas for the Fuzzy Logic risk assessment endpoints."""

from typing import Any
from pydantic import BaseModel, Field


class FileRiskInput(BaseModel):
    file_path: str = Field(..., description="Relative path of the source file")
    defect_probability: float = Field(
        ..., ge=0.0, le=1.0,
        description="Ensemble-averaged probability of defect (0-1) from the ML service",
    )
    alert_severity: float = Field(
        0.0, ge=0.0, le=1.0,
        description=(
            "Per-file weighted mean of CodeQL alert levels (0-1): "
            "error=1.0, warning=0.5, note=0.2, unknown=0.3"
        ),
    )
    security_severity: float = Field(
        0.0, ge=0.0, le=1.0,
        description=(
            "Per-file max CodeQL security-severity normalized from 0-10 to 0-1"
        ),
    )


class RiskAssessmentRequest(BaseModel):
    project_id: str | None = Field(
        None, description="Optional project identifier (echoed back in the response)"
    )
    files: list[FileRiskInput] = Field(
        ..., min_length=1,
        description="Batch of files with their ML defect probabilities and SCA scores",
    )


class OutlierInfo(BaseModel):
    """Outlier classification derived from the Five Number Summary membership functions.

    A file is an *extreme* outlier when its value for any input variable has full
    membership (≈ 1.0) in the VeryLow or VeryHigh fuzzy state — i.e. the value
    falls outside the outer fence (Q1 − 3·IQR or Q3 + 3·IQR).  Partial membership
    indicates a *mild* outlier (between inner and outer fences).
    """

    is_outlier: bool = Field(False, description="True if the file is an outlier in any input dimension")
    outlier_type: str | None = Field(
        None, description="'extreme' (outside outer fence) or 'mild' (between fences)"
    )
    outlier_direction: str | None = Field(
        None, description="'low' or 'high' — which tail the outlier belongs to"
    )
    details: dict[str, Any] = Field(
        default_factory=dict,
        description="Per-variable breakdown — only variables that triggered the flag are included",
    )


class KeyFactor(BaseModel):
    variable: str = Field(..., description="Input variable name")
    dominant_state: str = Field(..., description="Dominant fuzzy state")
    dominant_degree: float = Field(..., description="Membership degree of dominant state")
    description: str = Field(..., description="Human-readable interpretation")


class FileRiskResult(BaseModel):
    file_path: str
    defect_probability: float = Field(
        ..., ge=0.0, le=1.0, description="Original ML defect probability (echoed)"
    )
    risk_score: float = Field(
        ..., ge=0.0, le=100.0, description="Crisp fuzzy inference output (0-100)"
    )
    risk_level: str = Field(
        ..., description="Risk level: VERY_HIGH | HIGH | MEDIUM | LOW | VERY_LOW"
    )
    confidence: float = Field(
        ..., ge=0.0, le=1.0,
        description="Rule-based classification confidence hint, not statistical confidence"
    )
    memberships: dict[str, dict[str, float]] = Field(
        ...,
        description=(
            "Fuzzy membership degrees for each input variable. "
            "Keys per variable: very_low, low, medium, high, very_high."
        ),
    )
    outlier_info: OutlierInfo = Field(
        default_factory=OutlierInfo,
        description="Outlier detection result based on Five Number Summary MFs",
    )
    explanation: str = Field(
        "", description="Human-readable explanation of why this risk level was assigned"
    )
    key_factors: list[KeyFactor] = Field(
        default_factory=list,
        description="Ranked list of factors driving the risk assessment"
    )


class ProjectRiskSummary(BaseModel):
    overall_risk_level: str = Field(
        ..., description="Aggregated project risk level: VERY_HIGH | HIGH | MEDIUM | LOW | VERY_LOW"
    )
    overall_risk_score: float = Field(
        ..., ge=0.0, le=100.0, description="Mean of per-file risk scores"
    )
    very_high_risk_count: int = Field(0, ge=0)
    high_risk_count: int = Field(0, ge=0)
    medium_risk_count: int = Field(0, ge=0)
    low_risk_count: int = Field(0, ge=0)
    very_low_risk_count: int = Field(0, ge=0)
    outlier_count: int = Field(
        0, ge=0, description="Number of files flagged as outliers (extreme or mild)"
    )
    total_files: int = Field(..., ge=0)
    is_adaptive: bool = Field(
        ...,
        description=(
            "True when membership functions were derived from this project's data "
            "(Five Number Summary). False when fixed expert-chosen breakpoints were used "
            "(fewer than the minimum required files, or degenerate distributions)."
        ),
    )


class RiskAssessmentResponse(BaseModel):
    project_id: str | None
    file_results: list[FileRiskResult]
    project_summary: ProjectRiskSummary
