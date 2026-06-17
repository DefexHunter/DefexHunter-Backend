"""Pydantic schemas for the ML defect-prediction response.

These schemas are intentionally separate from the ML service's own schemas —
each microservice owns its own contract types and does not import across
service boundaries.
"""

import uuid
from typing import Any

from pydantic import BaseModel, Field


class FilePredictionRead(BaseModel):
    file_path: str
    defect_probability: float = Field(
        ..., ge=0.0, le=1.0, description="Ensemble-averaged probability of defect (0-1)"
    )
    is_defective: bool = Field(
        ..., description="True when the ensemble predicts class 1 (defective)"
    )


class ProjectPredictionResponse(BaseModel):
    project_id: uuid.UUID | None
    total_files: int
    defective_files: int
    defect_ratio: float = Field(..., description="Fraction of files predicted as defective")
    predictions: list[FilePredictionRead]
    ensemble_weights: dict[str, Any] = Field(
        ..., description="Weights used for each model in the ensemble"
    )
