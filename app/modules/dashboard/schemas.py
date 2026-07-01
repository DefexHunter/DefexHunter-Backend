"""Schemas for dashboard workflow status endpoints."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.modules.defect_prediction.schemas import EnsembleModelInfo, FilePrediction


WorkflowStepStatus = Literal[
    "not_started",
    "queued",
    "running",
    "ready",
    "failed",
    "stale",
]

WorkflowNextStep = Literal[
    "repository",
    "metrics",
    "ml",
    "sca",
    "risk",
    "report",
]


class DashboardProjectInfo(BaseModel):
    id: str
    name: str
    repo_full_name: str
    branch: str
    status: str
    current_commit_sha: str | None
    created_at: datetime
    updated_at: datetime
    last_activity_at: datetime | None = None
    last_analysis_started_at: datetime | None = None
    last_analysis_completed_at: datetime | None = None


class DashboardStepStatus(BaseModel):
    status: WorkflowStepStatus
    label: str
    commit_sha: str | None = None
    current_commit_sha: str | None = None
    is_current_commit: bool = False
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime | None = None
    progress_percent: int | None = Field(default=None, ge=0, le=100)
    error_message: str | None = None
    artifact_id: str | None = None
    artifact_available: bool = False


class DashboardWorkflow(BaseModel):
    overall_status: WorkflowStepStatus
    progress_percent: int = Field(..., ge=0, le=100)
    next_step: WorkflowNextStep | None = None
    next_step_label: str
    steps: dict[str, DashboardStepStatus]


class DashboardAnalysisSummary(BaseModel):
    total_files: int | None = None
    metrics_files_completed: int | None = None
    metrics_files_failed: int | None = None
    ml_total_files: int | None = None
    ml_defective_files: int | None = None
    ml_defect_ratio: float | None = None
    sca_issue_count: int | None = None
    sca_high_severity_count: int | None = None
    risk_level: str | None = None
    risk_score: float | None = None
    risk_total_files: int | None = None
    risk_outlier_count: int | None = None


class DashboardArtifacts(BaseModel):
    latest_sca_scan_id: str | None = None
    latest_risk_assessment_id: str | None = None
    combined_report_available: bool = False
    combined_report_formats: list[Literal["pdf", "docx", "csv"]] = Field(
        default_factory=lambda: ["pdf", "docx", "csv"]
    )


class DashboardProjectSummary(BaseModel):
    project: DashboardProjectInfo
    workflow: DashboardWorkflow
    summary: DashboardAnalysisSummary
    artifacts: DashboardArtifacts


class DashboardProjectsResponse(BaseModel):
    generated_at: datetime
    projects: list[DashboardProjectSummary]
    errors: dict[str, str] = Field(default_factory=dict)


class LatestMlPredictionSummary(BaseModel):
    project_id: str
    commit_sha: str | None = None
    current_commit_sha: str | None = None
    is_current_commit: bool = False
    status: WorkflowStepStatus
    total_files: int | None = None
    defective_files: int | None = None
    defect_ratio: float | None = None
    generated_at: datetime | None = None
    error_message: str | None = None
    predictions_available: bool = False


class LatestProjectPredictionResult(BaseModel):
    project_id: str
    commit_sha: str | None = None
    current_commit_sha: str | None = None
    is_current_commit: bool = False
    status: WorkflowStepStatus
    generated_at: datetime | None = None
    error_message: str | None = None
    model_info: EnsembleModelInfo | None = None
    predictions: list[FilePrediction] = Field(default_factory=list)
    summary: dict[str, int | float] = Field(default_factory=dict)
