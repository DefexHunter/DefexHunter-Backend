import httpx
from app.core.config import settings


class OllamaConfigError(ValueError):
    """Custom error for Ollama configuration failures."""


def is_ollama_cloud_host(host: str) -> bool:
    try:
        return httpx.URL(host).host in {"ollama.com", "www.ollama.com"}
    except Exception:
        return host.removeprefix("https://").removeprefix("http://") in {"ollama.com", "www.ollama.com"}


def get_ollama_host() -> str:
    if not settings.OLLAMA_BASE_URL:
        raise OllamaConfigError("OLLAMA_BASE_URL is not configured.")
    return settings.OLLAMA_BASE_URL.rstrip("/")


def get_ollama_headers(host: str) -> dict[str, str]:
    if not is_ollama_cloud_host(host):
        return {}
    if not settings.OLLAMA_API_KEY:
        raise OllamaConfigError("OLLAMA_API_KEY is required for Ollama Cloud API.")
    return {"Authorization": f"Bearer {settings.OLLAMA_API_KEY}"}


def get_ollama_model(host: str) -> str:
    if is_ollama_cloud_host(host):
        return settings.OLLAMA_CLOUD_MODEL
    return settings.OLLAMA_LOCAL_MODEL
