import pytest


@pytest.mark.asyncio
async def test_fl_assess_returns_real_risk_summary(client):
    response = await client.post(
        "/api/v1/fl/assess",
        json={
            "project_id": "project-1",
            "files": [
                {
                    "file_path": "src/a.py",
                    "defect_probability": 0.9,
                    "alert_severity": 0.8,
                    "security_severity": 0.7,
                },
                {
                    "file_path": "src/b.py",
                    "defect_probability": 0.2,
                    "alert_severity": 0.1,
                    "security_severity": 0.0,
                },
            ],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["project_id"] == "project-1"
    assert len(body["file_results"]) == 2
    assert body["project_summary"]["total_files"] == 2
    assert body["project_summary"]["overall_risk_level"]


@pytest.mark.asyncio
async def test_fl_health_is_exposed_from_root_app(client):
    response = await client.get("/api/v1/fl/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
