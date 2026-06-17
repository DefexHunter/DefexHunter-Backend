"""Reusable ML service logic shared by routes and in-process adapters."""

from pathlib import Path
from typing import Any

from .core.config import settings
from .logic.predictor import JM1_FEATURES, ensemble_predict, load_ensemble
from .schemas.ml import EnsembleModelInfo, PredictionResponse


def resolve_ensemble_path(ensemble_path: str | None = None) -> str:
    configured = ensemble_path or settings.ENSEMBLE_PATH
    candidates = [
        Path(configured),
        Path("services/ml") / configured,
        Path(__file__).resolve().parents[2] / configured,
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return configured


def _weights_dict(weights: tuple[float, float, float]) -> dict[str, float]:
    w_rf, w_xgb, w_svm = weights
    return {"RandomForest": w_rf, "XGBoost": w_xgb, "SVM": w_svm}


def load_runtime_bundle() -> dict[str, Any]:
    return load_ensemble(resolve_ensemble_path())


def predict_batch(
    bundle: dict[str, Any] | None,
    project_id: str | None,
    files: list[dict[str, Any]],
) -> PredictionResponse:
    if bundle is None:
        raise RuntimeError("Ensemble bundle is not loaded.")

    weights = settings.ensemble_weights_tuple
    file_paths = [f["file_path"] for f in files]
    metrics_list = [f["metrics"] for f in files]

    predictions = ensemble_predict(
        bundle=bundle,
        file_paths=file_paths,
        metrics_list=metrics_list,
        weights=weights,
    )

    defective = [p for p in predictions if p["is_defective"]]
    total = len(predictions)

    return PredictionResponse(
        project_id=project_id,
        total_files=total,
        defective_files=len(defective),
        defect_ratio=round(len(defective) / total, 4) if total > 0 else 0.0,
        predictions=predictions,
        ensemble_weights=_weights_dict(weights),
    )


def describe_model(bundle: dict[str, Any] | None) -> EnsembleModelInfo:
    weights = settings.ensemble_weights_tuple

    if bundle is None:
        return EnsembleModelInfo(
            rf_model_type="none",
            xgb_model_type="none",
            svm_model_type="none",
            feature_names=JM1_FEATURES,
            n_features=len(JM1_FEATURES),
            ensemble_weights=_weights_dict(weights),
            ensemble_path=resolve_ensemble_path(),
            status="not_loaded",
        )

    return EnsembleModelInfo(
        rf_model_type=type(bundle["rf_model"]).__name__,
        xgb_model_type=type(bundle["xgb_model"]).__name__,
        svm_model_type=type(bundle["svm_model"]).__name__,
        feature_names=JM1_FEATURES,
        n_features=len(JM1_FEATURES),
        ensemble_weights=_weights_dict(weights),
        ensemble_path=resolve_ensemble_path(),
        status="loaded",
    )
