"""Pydantic schemas for the defect prediction module."""

from typing import Any

from pydantic import BaseModel, Field


class FileMetricsInput(BaseModel):
    file_path: str = Field(..., description="Relative path of the source file")
    metrics: dict[str, Any] = Field(
        ..., description="JM1 metrics dict (keys are the standard JM1 feature names)"
    )


class PredictionRequest(BaseModel):
    project_id: str | None = Field(
        None, description="Optional project identifier (echoed back in the response)"
    )
    files: list[FileMetricsInput] = Field(
        ..., min_length=1, description="List of files with their JM1 metrics"
    )


class FilePrediction(BaseModel):
    file_path: str
    defect_probability: float = Field(
        ..., ge=0.0, le=1.0, description="Probability of defect (0–1)"
    )
    is_defective: bool = Field(
        ..., description="True when the model predicts class 1 (defective)"
    )
    source: str = Field(
        default="ml_service",
        description="Where the prediction came from: 'ml_service', 'local_fallback', or 'unavailable'",
    )


class PredictionResponse(BaseModel):
    project_id: str | None
    total_files: int
    defective_files: int
    defect_ratio: float = Field(..., description="Fraction of files predicted as defective")
    predictions: list[FilePrediction]
    model: str = Field(..., description="ML model used for prediction")
    source: str = Field(
        ..., description="Prediction source: 'ml_service' or 'local_fallback'"
    )


class ModelInfo(BaseModel):
    """Info about the DefexHunter-ML service and its loaded models."""

    service_url: str = Field(..., description="URL of the ML service")
    active_model: str = Field(..., description="Model currently configured for prediction")
    status: str = Field(
        ..., description="ML service status: 'ok', 'degraded', or 'unreachable'"
    )
    models_loaded: list[str] = Field(
        default_factory=list,
        description="List of model names loaded in the ML service",
    )
    available_models: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Training metrics and info for each available model",
    )


# Keep EnsembleModelInfo as an alias for backward compat with dashboard/schemas.py
EnsembleModelInfo = ModelInfo
