import pytest


@pytest.mark.asyncio
async def test_requirements_route_rejects_unsupported_formats(client):
    response = await client.post(
        "/api/v1/requirements/analyze",
        files={"file": ("requirements.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400
    assert "Unsupported file format" in response.json()["detail"]


@pytest.mark.asyncio
async def test_requirements_route_maps_transient_llm_errors_to_503(client, monkeypatch):
    from app.modules.textual_analysis import api
    from app.modules.textual_analysis.analyzer import LLMTransientError

    async def fail_analysis(extracted_text: str, file_name: str):
        raise LLMTransientError(
            "The AI requirements analysis provider is temporarily unavailable. "
            "Please retry the request."
        )

    monkeypatch.setattr(api, "analyze_requirements", fail_analysis)

    response = await client.post(
        "/api/v1/requirements/analyze",
        files={
            "file": (
                "requirements.csv",
                b"id,text\n1,The system shall authenticate users.\n",
                "text/csv",
            )
        },
    )

    assert response.status_code == 503
    assert "temporarily unavailable" in response.json()["detail"]
