from unittest.mock import patch, MagicMock

import httpx

from app.modules.defect_prediction.predictor import predict_files_batch

def test_predict_files_batch_chunking():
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


def test_local_fallback_uses_model_training_column_order():
    model = MagicMock()
    model.feature_names_in_ = ["branchCount", "d", "loc"]
    model.classes_ = [0, 1]
    model.predict_proba.return_value = [[0.25, 0.75]]
    metrics = {"LOC_TOTAL": 10, "HALSTEAD_DIFFICULTY": 2.5, "BRANCH_COUNT": 4}

    with (
        patch("httpx.Client.post", side_effect=httpx.ConnectError("down")),
        patch("app.modules.defect_prediction.predictor._load_fallback_model", return_value=model),
    ):
        results = predict_files_batch([{"file_path": "a.py", "metrics": metrics}])

    features = model.predict_proba.call_args.args[0]
    assert list(features.columns) == ["branchCount", "d", "loc"]
    assert features.iloc[0].tolist() == [4, 2.5, 10]
    assert results[0]["source"] == "local_fallback"
    assert results[0]["defect_probability"] == 0.75


def test_local_fallback_rejects_model_with_unknown_feature():
    model = MagicMock()
    model.feature_names_in_ = ["loc", "not_collected"]

    with (
        patch("httpx.Client.post", side_effect=httpx.ConnectError("down")),
        patch("app.modules.defect_prediction.predictor._load_fallback_model", return_value=model),
    ):
        results = predict_files_batch([{"file_path": "a.py", "metrics": {"LOC_TOTAL": 10}}])

    assert results[0]["source"] == "fallback_error"
    model.predict_proba.assert_not_called()
