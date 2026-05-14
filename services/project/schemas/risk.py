"""Pydantic schemas for the fuzzy-logic risk assessment response.

These schemas mirror the FL service's own contract types without importing
across service boundaries.
"""

import uuid
from typing import Any

from pydantic import BaseModel, Field


class FileOutlierInfo(BaseModel):
    """Mirrors ``OutlierInfo`` from the FL service."""

    is_outlier: bool = False
    outlier_type: str | None = None
    outlier_direction: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class RiskKeyFactor(BaseModel):
    variable: str
    dominant_state: str
    dominant_degree: float
    description: str


class FileRiskRead(BaseModel):
    file_path: str
    defect_probability: float = Field(
        ..., ge=0.0, le=1.0, description="ML defect probability (echoed)"
    )
    risk_score: float = Field(
        ..., ge=0.0, le=100.0, description="Crisp fuzzy output (0-100)"
    )
    risk_level: str = Field(
        ..., description="VERY_HIGH | HIGH | MEDIUM | LOW | VERY_LOW"
    )
    confidence: float = Field(
        ..., ge=0.0, le=1.0,
        description="Rule-based classification confidence hint, not statistical confidence"
    )
    memberships: dict[str, dict[str, float]] = Field(
        ..., description="Fuzzy membership degrees (5 states per input variable)"
    )
    outlier_info: FileOutlierInfo = Field(
        default_factory=FileOutlierInfo,
        description="Outlier detection result from Five Number Summary MFs",
    )
    explanation: str = Field(
        "", description="Human-readable explanation of risk level"
    )
    key_factors: list[RiskKeyFactor] = Field(
        default_factory=list,
        description="Ranked list of factors driving the risk assessment",
    )


class ProjectRiskSummaryRead(BaseModel):
    overall_risk_level: str
    overall_risk_score: float = Field(..., ge=0.0, le=100.0)
    very_high_risk_count: int = Field(0, ge=0)
    high_risk_count: int = Field(0, ge=0)
    medium_risk_count: int = Field(0, ge=0)
    low_risk_count: int = Field(0, ge=0)
    very_low_risk_count: int = Field(0, ge=0)
    outlier_count: int = Field(0, ge=0)
    total_files: int = Field(..., ge=0)
    is_adaptive: bool = Field(
        ...,
        description=(
            "True when MFs were derived from this project's data distribution. "
            "False when fixed fallback breakpoints were used."
        ),
    )


class ProjectRiskAssessmentResponse(BaseModel):
    project_id: uuid.UUID | None
    file_results: list[FileRiskRead]
    project_summary: ProjectRiskSummaryRead


class AnalyzeStartedResponse(BaseModel):
    project_id: str
    message: str
    scan_id: str | None = Field(
        None, description="SCA scan UUID (null if SCA service was unavailable)"
    )
