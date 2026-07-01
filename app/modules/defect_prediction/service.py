"""Defect prediction service logic.

Delegates batch inference to the DefexHunter-ML API service (with local
random_forest.pkl fallback handled inside predictor.py).
"""

import asyncio
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from . import repository
from .models import DefectPredictionAnalysis
from .predictor import (
    get_ml_service_health,
    get_ml_service_models,
    predict_files_batch,
)
from .schemas import ModelInfo, PredictionResponse
from app.core.config import settings


# ---------------------------------------------------------------------------
# Prediction
# ---------------------------------------------------------------------------

async def predict_batch(
    project_id: str | None,
    files: list[dict[str, Any]],
) -> PredictionResponse:
    """Run batch defect prediction via the ML service (or local fallback).

    Args:
        project_id: Optional project identifier echoed in the response.
        files:      List of dicts with keys ``file_path`` and ``metrics``.

    Returns:
        PredictionResponse with per-file predictions and summary stats.
    """
    predictions = await asyncio.to_thread(
        predict_files_batch,
        files,
        model=settings.ML_SERVICE_MODEL,
    )

    defective = [p for p in predictions if p["is_defective"]]
    total = len(predictions)

    # Determine the source for the response
    source = predictions[0].get("source", "unknown") if predictions else "unknown"

    return PredictionResponse(
        project_id=project_id,
        total_files=total,
        defective_files=len(defective),
        defect_ratio=round(len(defective) / total, 4) if total > 0 else 0.0,
        predictions=predictions,
        model=settings.ML_SERVICE_MODEL,
        source=source,
    )


# ---------------------------------------------------------------------------
# Model info
# ---------------------------------------------------------------------------

def describe_model() -> ModelInfo:
    """Return info about the active ML service and its loaded models."""
    health = get_ml_service_health()
    service_status = health.get("status", "unknown")
    models_loaded = health.get("models_loaded", [])

    from .predictor import _load_fallback_model
    if service_status not in {"ok", "loaded"}:
        try:
            fallback = _load_fallback_model()
            if fallback is not None:
                service_status = "loaded"
        except Exception:
            # Best-effort fallback probe: ignore errors so model info remains available.
            pass

    available_models = get_ml_service_models()

    return ModelInfo(
        service_url=settings.ML_SERVICE_URL,
        active_model=settings.ML_SERVICE_MODEL,
        status=service_status,
        models_loaded=models_loaded,
        available_models=available_models,
    )


# ---------------------------------------------------------------------------
# DB helpers (unchanged)
# ---------------------------------------------------------------------------

async def get_latest_for_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
) -> DefectPredictionAnalysis | None:
    return await repository.get_latest_for_project(db, project_id=project_id)


async def upsert_for_project_commit(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    result_json: dict,
) -> DefectPredictionAnalysis:
    return await repository.upsert_for_project_commit(
        db,
        project_id=project_id,
        commit_sha=commit_sha,
        result_json=result_json,
    )
