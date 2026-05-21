import pytest


@pytest.mark.asyncio
async def test_requirements_route_rejects_unsupported_formats(client):
    response = await client.post(
        "/api/v1/requirements/analyze",
        files={"file": ("requirements.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400
    assert "Unsupported file format" in response.json()["detail"]
