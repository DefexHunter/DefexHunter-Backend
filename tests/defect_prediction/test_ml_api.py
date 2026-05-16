import pytest


@pytest.mark.asyncio
async def test_ml_model_info_is_available(client):
    response = await client.get("/api/v1/ml/model/info")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] in {"loaded", "not_loaded"}
    assert body["n_features"] == 21


@pytest.mark.asyncio
async def test_ml_predict_uses_real_model_bundle(client, jm1_metrics):
    response = await client.post(
        "/api/v1/ml/predict",
        json={
            "project_id": "project-ml",
            "files": [
                {"file_path": "src/main.py", "metrics": jm1_metrics},
            ],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["project_id"] == "project-ml"
    assert body["total_files"] == 1
    assert len(body["predictions"]) == 1
    assert 0.0 <= body["predictions"][0]["defect_probability"] <= 1.0
