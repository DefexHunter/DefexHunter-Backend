"""ML prediction endpoints."""

import logging

from fastapi import APIRouter, Depends, HTTPException, status

from ...core.deps import get_ensemble
from ...schemas.ml import EnsembleModelInfo, PredictionRequest, PredictionResponse
from ...service import describe_model, predict_batch

logger = logging.getLogger("ml.routes")

router = APIRouter()


@router.post(
    "/predict",
    response_model=PredictionResponse,
    summary="Predict defect probability for a batch of files using the ensemble",
)
async def predict_defects(
    body: PredictionRequest,
    bundle=Depends(get_ensemble),
):
    """Accept a list of files with their JM1 metrics and return per-file
    defect probabilities using the RF + XGBoost + SVM weighted ensemble.
    """
    if bundle is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Ensemble bundle is not loaded. "
                "Ensure model/v1.pkl exists and the service started correctly."
            ),
        )
    return predict_batch(
        bundle=bundle,
        project_id=body.project_id,
        files=[
            {"file_path": file.file_path, "metrics": file.metrics}
            for file in body.files
        ],
    )


@router.get(
    "/model/info",
    response_model=EnsembleModelInfo,
    summary="Return metadata about the loaded ensemble",
)
async def model_info(bundle=Depends(get_ensemble)):
    """Return the ensemble component types, expected feature names, and weights."""
    return describe_model(bundle)
