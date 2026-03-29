"""ML prediction endpoints."""

import logging

from fastapi import APIRouter, Depends, HTTPException, status

from ...core.config import settings
from ...core.deps import get_ensemble
from ...logic.predictor import JM1_FEATURES, ensemble_predict
from ...schemas.ml import EnsembleModelInfo, PredictionRequest, PredictionResponse

logger = logging.getLogger("ml.routes")

router = APIRouter()


def _weights_dict(weights: tuple[float, float, float]) -> dict[str, float]:
    w_rf, w_xgb, w_svm = weights
    return {"RandomForest": w_rf, "XGBoost": w_xgb, "SVM": w_svm}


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

    weights = settings.ensemble_weights_tuple
    file_paths = [f.file_path for f in body.files]
    metrics_list = [f.metrics for f in body.files]

    predictions = ensemble_predict(
        bundle=bundle,
        file_paths=file_paths,
        metrics_list=metrics_list,
        weights=weights,
    )

    defective = [p for p in predictions if p["is_defective"]]
    total = len(predictions)

    return PredictionResponse(
        project_id=body.project_id,
        total_files=total,
        defective_files=len(defective),
        defect_ratio=round(len(defective) / total, 4) if total > 0 else 0.0,
        predictions=predictions,
        ensemble_weights=_weights_dict(weights),
    )


@router.get(
    "/model/info",
    response_model=EnsembleModelInfo,
    summary="Return metadata about the loaded ensemble",
)
async def model_info(bundle=Depends(get_ensemble)):
    """Return the ensemble component types, expected feature names, and weights."""
    weights = settings.ensemble_weights_tuple

    if bundle is None:
        return EnsembleModelInfo(
            rf_model_type="none",
            xgb_model_type="none",
            svm_model_type="none",
            feature_names=JM1_FEATURES,
            n_features=len(JM1_FEATURES),
            ensemble_weights=_weights_dict(weights),
            ensemble_path=settings.ENSEMBLE_PATH,
            status="not_loaded",
        )

    return EnsembleModelInfo(
        rf_model_type=type(bundle["rf_model"]).__name__,
        xgb_model_type=type(bundle["xgb_model"]).__name__,
        svm_model_type=type(bundle["svm_model"]).__name__,
        feature_names=JM1_FEATURES,
        n_features=len(JM1_FEATURES),
        ensemble_weights=_weights_dict(weights),
        ensemble_path=settings.ENSEMBLE_PATH,
        status="loaded",
    )
