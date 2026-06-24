import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.metrics.models import ExtractionStatus
from app.modules.projects.models import ProjectStatus


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    repo_full_name: str = Field(
        ...,
        min_length=3,
        max_length=255,
        description="GitHub repo in owner/repo format",
        examples=["octocat/Hello-World"],
        pattern=r"^[^/]+/[^/]+$",
    )
    branch: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Branch name to track",
        examples=["main"],
    )

    @field_validator("repo_full_name")
    @classmethod
    def validate_repo_full_name(cls, value: str) -> str:
        parts = value.split("/")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            raise ValueError(
                "repo_full_name must be in 'owner/repo' format "
                "with non-empty owner and repo name."
            )
        return value


class ProjectRead(BaseModel):
    id: uuid.UUID
    name: str
    repo_full_name: str
    branch: str
    last_commit_sha: str
    status: ProjectStatus
    user_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class GitHubRepoRead(BaseModel):
    id: int
    full_name: str
    private: bool
    default_branch: str
    description: str | None = None
    html_url: str


class GitHubBranchRead(BaseModel):
    name: str
    commit_sha: str


class FileMetricsRead(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    file_path: str
    commit_sha: str
    metrics_json: dict[str, Any] | None
    function_metrics: list[dict[str, Any]] | None
    status: ExtractionStatus
    error_message: str | None
    created_at: datetime

    @model_validator(mode="after")
    def strip_nested_file_path(self):
        if isinstance(self.metrics_json, dict) and "file_path" in self.metrics_json:
            self.metrics_json = {
                key: value
                for key, value in self.metrics_json.items()
                if key != "file_path"
            }
        return self

    model_config = {"from_attributes": True}


class ExtractionStatusRead(BaseModel):
    project_id: uuid.UUID
    total: int
    completed: int
    failed: int
    pending: int


class FilePredictionRead(BaseModel):
    file_path: str
    defect_probability: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Ensemble-averaged probability of defect (0-1)",
    )
    is_defective: bool = Field(
        ...,
        description="True when the ensemble predicts class 1 (defective)",
    )
    source: str = Field(
        default="ml_service",
        description="Prediction source: 'ml_service', 'local_fallback', or 'unavailable'",
    )


class ProjectPredictionResponse(BaseModel):
    project_id: uuid.UUID | None
    total_files: int
    defective_files: int
    defect_ratio: float = Field(
        ...,
        description="Fraction of files predicted as defective",
    )
    predictions: list[FilePredictionRead]
    model: str = Field(default="random_forest", description="ML model used for prediction")
    source: str = Field(default="ml_service", description="Prediction source: 'ml_service' or 'local_fallback'")

class FileOutlierInfo(BaseModel):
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
        ...,
        ge=0.0,
        le=1.0,
        description="ML defect probability (echoed)",
    )
    risk_score: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Crisp fuzzy output (0-100)",
    )
    risk_level: str = Field(
        ...,
        description="VERY_HIGH | HIGH | MEDIUM | LOW | VERY_LOW",
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Rule-based classification confidence hint, not statistical confidence",
    )
    memberships: dict[str, dict[str, float]] = Field(
        ...,
        description="Fuzzy membership degrees (5 states per input variable)",
    )
    outlier_info: FileOutlierInfo = Field(
        default_factory=FileOutlierInfo,
        description="Outlier detection result from Five Number Summary MFs",
    )
    explanation: str = Field(
        "",
        description="Human-readable explanation of risk level",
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
        None,
        description="SCA scan UUID (null if SCA service was unavailable)",
    )


class SectionStatusResponse(BaseModel):
    status: str = Field(
        ...,
        description="Not Started, In Progress, Ready, or Failed",
    )
    commit_sha: str | None = Field(
        None,
        description="The commit SHA associated with this analysis section.",
    )
    project_id: uuid.UUID | None = None
    module: str | None = Field(
        None,
        description="metrics, ml, sca, or analysis",
    )
    status_code: str | None = Field(
        None,
        description="not_started, queued, running, ready, failed, or stale",
    )
    current_commit_sha: str | None = None
    is_current_commit: bool | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime | None = None
    progress_percent: int | None = Field(default=None, ge=0, le=100)
    error_message: str | None = None
    artifact_id: str | None = None
    artifact_available: bool | None = None


class ProjectScanRunRequest(BaseModel):
    language: str | None = Field(
        None,
        description="Programming language (null = auto-detect)",
    )
    enable_llm: bool = True
    llm_workers: int = Field(default=10, ge=1, le=50)


class LatestCommitResponse(BaseModel):
    commit_sha: str


class ProjectFileContentResponse(BaseModel):
    project_id: uuid.UUID
    repo_full_name: str
    path: str
    ref: str
    commit_sha: str | None
    branch: str | None
    sha: str | None
    size: int | None
    encoding: str | None
    content: str | None
    content_base64: str | None
    is_binary: bool
