"""ML predictor — loads the ensemble bundle and runs batch inference.

The ensemble bundle is a single pickle dict (v1.pkl) with keys:
    rf_model      — trained RandomForest classifier
    xgb_model     — trained XGBoost classifier
    svm_model     — trained SVM classifier
    best_features — dict mapping model name -> numpy array of column indices
                    keys: "RandomForest", "XGBoost", "SVM"
    imputer       — fitted sklearn imputer  (applied first)
    scaler        — fitted sklearn scaler   (applied second)

Inference pipeline (mirrors ReadyToBeUsed.ipynb):
    raw X  ->  imputer  ->  scaler  ->  per-model column selection
           ->  predict_proba  ->  weighted average  ->  argmax
"""

import logging
import pickle
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger("ml.predictor")

# The 21 JM1 feature names in the exact order they were used during training.
# Incoming metrics dicts are mapped to this order; missing keys default to 0.
JM1_FEATURES = [
    "LOC_BLANK",
    "BRANCH_COUNT",
    "LOC_CODE_AND_COMMENT",
    "LOC_COMMENTS",
    "CYCLOMATIC_COMPLEXITY",
    "DESIGN_COMPLEXITY",
    "ESSENTIAL_COMPLEXITY",
    "LOC_EXECUTABLE",
    "HALSTEAD_CONTENT",
    "HALSTEAD_DIFFICULTY",
    "HALSTEAD_EFFORT",
    "HALSTEAD_ERROR_EST",
    "HALSTEAD_LENGTH",
    "HALSTEAD_LEVEL",
    "HALSTEAD_PROG_TIME",
    "HALSTEAD_VOLUME",
    "NUM_OPERANDS",
    "NUM_OPERATORS",
    "NUM_UNIQUE_OPERANDS",
    "NUM_UNIQUE_OPERATORS",
    "LOC_TOTAL",
]

# Required keys inside the ensemble pickle dict
_REQUIRED_KEYS = {"rf_model", "xgb_model", "svm_model", "best_features", "imputer", "scaler"}


def load_ensemble(ensemble_path: str) -> dict[str, Any]:
    """Load the ensemble bundle from a pickle file.

    Args:
        ensemble_path: Path to the .pkl file that contains the ensemble dict.

    Returns:
        The ensemble dict with keys: rf_model, xgb_model, svm_model,
        best_features, imputer, scaler.

    Raises:
        FileNotFoundError: if the file does not exist.
        ValueError: if the loaded object is not the expected dict structure.
    """
    path = Path(ensemble_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Ensemble bundle not found at '{ensemble_path}'. "
            "Place your v1.pkl inside the services/ml/model/ directory."
        )

    with open(path, "rb") as f:
        bundle = pickle.load(f)

    if not isinstance(bundle, dict):
        raise ValueError(
            f"Expected a dict inside the pickle file, got {type(bundle).__name__}. "
            "The bundle must contain keys: " + ", ".join(sorted(_REQUIRED_KEYS))
        )

    missing = _REQUIRED_KEYS - bundle.keys()
    if missing:
        raise ValueError(
            f"Ensemble bundle is missing required keys: {missing}. "
            f"Found keys: {set(bundle.keys())}"
        )

    logger.info(
        "Ensemble bundle loaded from '%s'  (rf=%s  xgb=%s  svm=%s)",
        ensemble_path,
        type(bundle["rf_model"]).__name__,
        type(bundle["xgb_model"]).__name__,
        type(bundle["svm_model"]).__name__,
    )
    return bundle


def _build_feature_matrix(metrics_list: list[dict]) -> np.ndarray:
    """Convert a list of JM1 metrics dicts into a (n_files, 21) float64 matrix.

    Missing or None values default to 0.0.
    """
    rows: list[list[float]] = []
    for m in metrics_list:
        row: list[float] = []
        for feat in JM1_FEATURES:
            value = m.get(feat)
            if value is None:
                row.append(0.0)
            else:
                row.append(float(value))
        rows.append(row)
    return np.array(rows, dtype=np.float64)


def ensemble_predict(
    bundle: dict[str, Any],
    file_paths: list[str],
    metrics_list: list[dict],
    weights: tuple[float, float, float] = (1.0, 1.0, 1.0),
    threshold: float = 0.5,
) -> list[dict]:
    """Run batch defect prediction using the weighted ensemble.

    Pipeline (matches ReadyToBeUsed.ipynb):
        1. Build raw feature matrix from JM1 metrics dicts
        2. Apply imputer  (handles NaN / missing values)
        3. Apply scaler   (standardises features)
        4. Per-model feature selection via best_features indices
        5. predict_proba from each of the 3 models
        6. Weighted average of the three probability matrices
        7. argmax -> final class (0 = clean, 1 = defective)

    Args:
        bundle:       Ensemble dict returned by load_ensemble().
        file_paths:   Parallel list of file path strings.
        metrics_list: List of JM1 metrics dicts (one per file).
        weights:      (w_rf, w_xgb, w_svm) relative weights for the ensemble.
        threshold:    Probability of class-1 above which a file is defective.

    Returns:
        List of dicts: {file_path, defect_probability, is_defective}
    """
    if not metrics_list:
        return []

    rf_model = bundle["rf_model"]
    xgb_model = bundle["xgb_model"]
    svm_model = bundle["svm_model"]
    best_features = bundle["best_features"]
    imputer = bundle["imputer"]
    scaler = bundle["scaler"]

    # Step 1 — raw feature matrix
    X = _build_feature_matrix(metrics_list)

    # Step 2 — imputation
    X = imputer.transform(X)

    # Step 3 — scaling
    X = scaler.transform(X)

    # Step 4 & 5 — per-model feature selection + predict_proba
    X_rf = X[:, best_features["RandomForest"]]
    X_xgb = X[:, best_features["XGBoost"]]
    X_svm = X[:, best_features["SVM"]]

    rf_prob = rf_model.predict_proba(X_rf)
    xgb_prob = xgb_model.predict_proba(X_xgb)
    svm_prob = svm_model.predict_proba(X_svm)

    # Step 6 — weighted average
    w_rf, w_xgb, w_svm = weights
    total_weight = w_rf + w_xgb + w_svm
    if total_weight == 0:
        logger.error("Ensemble weights must not sum to zero; received weights: %s", weights)
        raise ValueError("Ensemble weights must not all be zero or sum to zero.")
    if total_weight == 0:
        logger.error("Ensemble weights must not sum to zero; received weights: %s", weights)
        raise ValueError("Ensemble weights must not all be zero or sum to zero.")
    final_prob = (w_rf * rf_prob + w_xgb * xgb_prob + w_svm * svm_prob) / total_weight

    # Step 7 — final class via argmax
    final_pred = np.argmax(final_prob, axis=1)

    # Determine which column index corresponds to class 1 (defective).
    # All three models share the same class ordering after training.
    classes = list(rf_model.classes_)
    if 1 in classes:
        defect_idx = classes.index(1)
    elif "1" in classes:
        defect_idx = classes.index("1")
    else:
        defect_idx = len(classes) - 1
        logger.warning(
            "Could not find class label '1' in rf_model.classes_ %s; "
            "using last column (index %d) as defect probability.",
            classes,
            defect_idx,
        )

    results = []
    for file_path, prob_row, pred in zip(file_paths, final_prob, final_pred):
        defect_prob = float(round(prob_row[defect_idx], 6))
        results.append(
            {
                "file_path": file_path,
                "defect_probability": defect_prob,
                # Use argmax-derived class so the result is consistent with the
                # ensemble's own decision boundary rather than a fixed threshold.
                "is_defective": bool(pred == (1 if 1 in classes else classes[-1])),
            }
        )

    return results
