import pytest
from unittest.mock import patch, MagicMock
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
        assert results[0]["defect_probability"] == 0.7
        assert results[0]["is_defective"] is False
        assert results[105]["defect_probability"] == 0.8
        assert results[105]["is_defective"] is True
