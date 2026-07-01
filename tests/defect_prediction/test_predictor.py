from unittest.mock import patch, MagicMock
import pytest


def test_predict_files_batch_chunking():
    from app.modules.defect_prediction.predictor import predict_files_batch

    mock_response = MagicMock()
    mock_response.status_code = 200
    # Return predictions for first chunk (100 files) and second chunk (10 files)
    mock_response.json.side_effect = [
        [{"prediction": 0, "probability": 0.7}] * 100,
        [{"prediction": 1, "probability": 0.8}] * 10
    ]
    
    with patch("httpx.Client.post", return_value=mock_response) as mock_post:
        files = [{"file_path": f"src/file_{i}.py", "metrics": {"LOC_TOTAL": 10}} for i in range(110)]
        results = predict_files_batch(files)
        
        assert mock_post.call_count == 2
        assert len(results) == 110
        assert results[0]["defect_probability"] == 0.3
        assert results[0]["is_defective"] is False
        assert results[105]["defect_probability"] == 0.8
        assert results[105]["is_defective"] is True


def test_predict_files_batch_fails_when_both_backends_fail():
    from app.modules.defect_prediction.predictor import (
        PredictionUnavailableError,
        predict_files_batch,
    )

    files = [{"file_path": "src/main.py", "metrics": {"LOC_TOTAL": 10}}]
    with (
        patch(
            "app.modules.defect_prediction.predictor._call_ml_service_batch",
            side_effect=RuntimeError("remote down"),
        ),
        patch(
            "app.modules.defect_prediction.predictor._call_local_fallback",
            side_effect=PredictionUnavailableError("model missing"),
        ),
        pytest.raises(PredictionUnavailableError),
    ):
        predict_files_batch(files)


def test_predict_files_batch_rejects_missing_remote_results():
    from app.modules.defect_prediction.predictor import (
        PredictionUnavailableError,
        predict_files_batch,
    )

    response = MagicMock()
    response.json.return_value = []
    with (
        patch("httpx.Client.post", return_value=response),
        patch(
            "app.modules.defect_prediction.predictor._call_local_fallback",
            side_effect=PredictionUnavailableError("model missing"),
        ),
        pytest.raises(PredictionUnavailableError),
    ):
        predict_files_batch([{"file_path": "src/main.py", "metrics": {}}])
