"""Defect prediction API routes."""

from fastapi import APIRouter, Depends, HTTPException, status

from app.modules.defect_prediction.schemas import (
    EnsembleModelInfo,
    PredictionRequest,
    PredictionResponse,
)
from app.modules.defect_prediction.service import describe_model, predict_batch
from services.ml.app.core.deps import get_ensemble

router = APIRouter()


@router.post(
    "/predict",
    response_model=PredictionResponse,
    summary="Predict defect probability for a batch of files",
)
async def predict_defects(
    body: PredictionRequest,
    bundle=Depends(get_ensemble),
):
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
    return describe_model(bundle)
