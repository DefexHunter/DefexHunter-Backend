import pytest


def test_ollama_cloud_requires_api_key(monkeypatch):
    from app.core.config import settings
    from app.modules.textual_analysis.analyzer import LLMTransientError, _ollama_headers

    monkeypatch.setattr(settings, "OLLAMA_API_KEY", "")

    with pytest.raises(LLMTransientError, match="OLLAMA_API_KEY is required"):
        _ollama_headers("https://ollama.com")


def test_ollama_cloud_headers_use_bearer_token(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "OLLAMA_API_KEY", "test-key")

    from app.modules.textual_analysis.analyzer import _ollama_headers

    assert _ollama_headers("https://ollama.com") == {
        "Authorization": "Bearer test-key",
    }


def test_local_ollama_app_does_not_require_api_key(monkeypatch):
    from app.core.config import settings
    from app.modules.textual_analysis.analyzer import _ollama_headers

    monkeypatch.setattr(settings, "OLLAMA_API_KEY", "")

    assert _ollama_headers("http://localhost:11434") == {}


def test_local_ollama_app_ignores_api_key(monkeypatch):
    from app.core.config import settings
    from app.modules.textual_analysis.analyzer import _ollama_headers

    monkeypatch.setattr(settings, "OLLAMA_API_KEY", "ignored-key")

    assert _ollama_headers("http://host.docker.internal:11434") == {}


def test_ollama_model_uses_cloud_model_for_cloud_host(monkeypatch):
    from app.core.config import settings
    from app.modules.textual_analysis.analyzer import _ollama_model

    monkeypatch.setattr(settings, "OLLAMA_CLOUD_MODEL", "qwen3-coder:480b")

    assert _ollama_model("https://ollama.com") == "qwen3-coder:480b"


def test_ollama_model_uses_local_model_for_local_host(monkeypatch):
    from app.core.config import settings
    from app.modules.textual_analysis.analyzer import _ollama_model

    monkeypatch.setattr(settings, "OLLAMA_LOCAL_MODEL", "qwen3-coder:480b-cloud")

    assert _ollama_model("http://host.docker.internal:11434") == "qwen3-coder:480b-cloud"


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
    from app.modules.textual_analysis import service
    from app.modules.textual_analysis.analyzer import LLMTransientError

    async def fail_analysis(extracted_text: str, file_name: str):
        raise LLMTransientError(
            "The AI requirements analysis provider is temporarily unavailable. "
            "Please retry the request."
        )

    monkeypatch.setattr(service, "analyze_requirements", fail_analysis)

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
