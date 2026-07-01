"""ML predictor — calls DefexHunter-ML API service with local random_forest.pkl fallback.

Primary path:
    POST {ML_SERVICE_URL}/predict/batch  →  list of predictions

Fallback path (when ML service is unreachable or returns an error):
    Load model/random_forest.pkl  →  sklearn RandomForestClassifier  →  predict locally

Feature mapping:
    The backend collects JM1-named metrics; the ML service uses its own field names.
    _map_metrics() translates between the two.
"""

from __future__ import annotations

import logging
import joblib
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from app.core.config import settings

logger = logging.getLogger("ml.predictor")


class PredictionUnavailableError(RuntimeError):
    """Raised when neither prediction backend can produce valid results."""

# ---------------------------------------------------------------------------
# Feature-name mapping: JM1 backend names  →  ML service field names
# ---------------------------------------------------------------------------
_JM1_TO_ML: dict[str, str] = {
    "LOC_TOTAL":                "loc",
    "ESSENTIAL_COMPLEXITY":     "ev(g)",
    "DESIGN_COMPLEXITY":        "iv(g)",
    "HALSTEAD_LENGTH":          "n",
    "HALSTEAD_LEVEL":           "l",
    "HALSTEAD_DIFFICULTY":      "d",
    "HALSTEAD_CONTENT":         "i",
    "HALSTEAD_PROG_TIME":       "t",
    "LOC_EXECUTABLE":           "lOCode",
    "LOC_COMMENTS":             "lOComment",
    "LOC_BLANK":                "lOBlank",
    "LOC_CODE_AND_COMMENT":     "locCodeAndComment",
    "NUM_UNIQUE_OPERATORS":     "uniq_Op",
    "NUM_UNIQUE_OPERANDS":      "uniq_Opnd",
    "BRANCH_COUNT":             "branchCount",
}

# Ordered list of ML service feature names (same order as model was trained)
ML_FEATURE_ORDER = [
    "loc", "ev(g)", "iv(g)", "n", "l", "d", "i", "t",
    "lOCode", "lOComment", "lOBlank", "locCodeAndComment",
    "uniq_Op", "uniq_Opnd", "branchCount",
]


def _map_metrics(metrics: dict[str, Any]) -> dict[str, float]:
    """Translate a JM1 metrics dict into the ML service's CodeFeatures format.

    Missing values default to 0.0.
    """
    mapped: dict[str, float] = {}
    for jm1_key, ml_key in _JM1_TO_ML.items():
        value = metrics.get(jm1_key)
        mapped[ml_key] = float(value) if value is not None else 0.0
    return mapped


# ---------------------------------------------------------------------------
# ML Service HTTP call
# ---------------------------------------------------------------------------

def _build_batch_payload(files: list[dict[str, Any]], model: str) -> list[dict]:
    """Build the list of PredictRequest dicts for the ML service batch endpoint."""
    return [
        {
            "features": _map_metrics(file["metrics"]),
            "model": model,
        }
        for file in files
    ]


def _call_ml_service_batch(
    files: list[dict[str, Any]],
    model: str,
) -> list[dict[str, Any]]:
    """POST to /predict/batch and return parsed results in chunks of 100.

    Raises:
        httpx.HTTPError or httpx.TimeoutException on failure.
    """
    base_url = settings.ML_SERVICE_URL.rstrip("/")
    chunk_size = 100
    results = []

    with httpx.Client(timeout=settings.ML_SERVICE_TIMEOUT) as client:
        for i in range(0, len(files), chunk_size):
            chunk = files[i : i + chunk_size]
            payload = {"requests": _build_batch_payload(chunk, model)}
            response = client.post(f"{base_url}/predict/batch", json=payload)
            response.raise_for_status()
            service_results = response.json()
            if not isinstance(service_results, list) or len(service_results) != len(chunk):
                raise PredictionUnavailableError(
                    "ML service returned an invalid number of predictions."
                )

            for file, sr in zip(chunk, service_results):
                if not isinstance(sr, dict):
                    raise PredictionUnavailableError("ML service returned an invalid prediction.")
                prediction = int(sr.get("prediction", 0))
                raw_prob = float(sr.get("probability", 0.0))
                if prediction not in {0, 1} or not 0.0 <= raw_prob <= 1.0:
                    raise PredictionUnavailableError("ML service returned an invalid prediction.")
                # The ML service returns confidence score for the predicted class.
                # For the backend, we want defect_probability to consistently represent class 1 (defective).
                defect_prob = raw_prob if prediction == 1 else (1.0 - raw_prob)
                results.append(
                    {
                        "file_path": file["file_path"],
                        "defect_probability": round(defect_prob, 6),
                        "is_defective": prediction == 1,
                        "source": "ml_service",
                    }
                )
    return results


# ---------------------------------------------------------------------------
# Local fallback: random_forest.pkl
# ---------------------------------------------------------------------------

_fallback_model: Any = None


def _load_fallback_model() -> Any:
    """Load random_forest.pkl lazily (once per process)."""
    global _fallback_model
    if _fallback_model is not None:
        return _fallback_model

    candidates = [
        Path("model/random_forest.pkl"),
        Path(__file__).resolve().parents[3] / "model/random_forest.pkl",
    ]
    for path in candidates:
        if path.exists():
            try:
                _fallback_model = joblib.load(path)
                logger.info("Fallback random_forest.pkl loaded from '%s'", path)
                return _fallback_model
            except Exception as exc:
                logger.error("Failed to load fallback model from '%s': %s", path, exc, exc_info=True)

    logger.warning("random_forest.pkl not found or failed to load in any candidate path: %s", candidates)
    return None


def _call_local_fallback(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Run predictions using the local random_forest.pkl model."""
    model = _load_fallback_model()
    if model is None:
        raise PredictionUnavailableError("Local fallback model is unavailable.")

    # Build feature matrix in ML_FEATURE_ORDER
    rows: list[list[float]] = []
    for file in files:
        mapped = _map_metrics(file["metrics"])
        rows.append([mapped.get(feat, 0.0) for feat in ML_FEATURE_ORDER])

    X = np.array(rows, dtype=np.float64)

    try:
        proba = model.predict_proba(X)
        classes = list(model.classes_)
        # Find the column index for class 1 (defective)
        defect_idx = classes.index(1) if 1 in classes else len(classes) - 1
    except Exception as exc:
        raise PredictionUnavailableError("Local fallback prediction failed.") from exc

    if len(proba) != len(files):
        raise PredictionUnavailableError("Local fallback returned an invalid number of predictions.")

    results = []
    for file, prob_row in zip(files, proba):
        defect_prob = float(round(prob_row[defect_idx], 6))
        results.append(
            {
                "file_path": file["file_path"],
                "defect_probability": defect_prob,
                "is_defective": defect_prob >= 0.5,
                "source": "local_fallback",
            }
        )
    return results


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def predict_files_batch(
    files: list[dict[str, Any]],
    model: str | None = None,
) -> list[dict[str, Any]]:
    """Run batch defect prediction.

    First tries the remote ML service; falls back to local random_forest.pkl
    if the service is unreachable or returns an error.

    Args:
        files:  List of dicts with keys ``file_path`` and ``metrics``
                (JM1-named metrics dict).
        model:  ML service model name (default: settings.ML_SERVICE_MODEL).

    Returns:
        List of dicts: {file_path, defect_probability, is_defective, source}
    """
    if not files:
        return []

    chosen_model = model or settings.ML_SERVICE_MODEL

    try:
        results = _call_ml_service_batch(files, chosen_model)
        logger.debug(
            "ML service returned %d predictions (model=%s)", len(results), chosen_model
        )
        return results
    except Exception as exc:
        logger.warning(
            "ML service call failed (%s: %s); falling back to local random_forest.pkl",
            type(exc).__name__,
            exc,
        )
        try:
            return _call_local_fallback(files)
        except Exception as fallback_exc:
            raise PredictionUnavailableError(
                "Defect prediction is temporarily unavailable."
            ) from fallback_exc


def get_ml_service_health() -> dict[str, Any]:
    """Call /health on the ML service; return the response dict or an error dict."""
    base_url = settings.ML_SERVICE_URL.rstrip("/")
    try:
        with httpx.Client(timeout=settings.ML_SERVICE_TIMEOUT) as client:
            resp = client.get(f"{base_url}/health")
            resp.raise_for_status()
            return resp.json()
    except Exception as exc:
        return {"status": "unreachable", "error": str(exc)}


def get_ml_service_models() -> list[dict[str, Any]]:
    """Call /models on the ML service; return model info list."""
    base_url = settings.ML_SERVICE_URL.rstrip("/")
    try:
        with httpx.Client(timeout=settings.ML_SERVICE_TIMEOUT) as client:
            resp = client.get(f"{base_url}/models")
            resp.raise_for_status()
            return resp.json()
    except Exception as exc:
        logger.warning("Could not fetch /models from ML service: %s", exc)
        return []
