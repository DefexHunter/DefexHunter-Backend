"""Pydantic schemas for the ML prediction endpoints."""

from typing import Any

from pydantic import BaseModel, Field


class FileMetricsInput(BaseModel):
    file_path: str = Field(..., description="Relative path of the source file")
    metrics: dict[str, Any] = Field(
        ..., description="JM1 metrics dict (keys include the 35 JM1 feature names)"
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
        ..., ge=0.0, le=1.0, description="Ensemble-averaged probability of defect (0–1)"
    )
    is_defective: bool = Field(
        ..., description="True when the ensemble argmax predicts class 1 (defective)"
    )


class PredictionResponse(BaseModel):
    project_id: str | None
    total_files: int
    defective_files: int
    defect_ratio: float = Field(..., description="Fraction of files predicted as defective")
    predictions: list[FilePrediction]
    ensemble_weights: dict[str, float] = Field(
        ..., description="Weights used for each model in the ensemble"
    )


class EnsembleModelInfo(BaseModel):
    rf_model_type: str
    xgb_model_type: str
    svm_model_type: str
    feature_names: list[str] = Field(..., description="Ordered list of 35 JM1 input features")
    n_features: int
    ensemble_weights: dict[str, float]
    ensemble_path: str
    status: str = Field(..., description="'loaded' or 'not_loaded'")
