"""Unit-test environment defaults.
These values let app modules import without relying on a local .env file,
PostgreSQL, Docker, GitHub, or LLM credentials.
"""

import os

import pytest


os.environ.setdefault("SECRET_KEY", "unit-test-secret")
os.environ.setdefault("FERNET_KEY", "lKBWzC8qH5hxjw6hQ7vM7Y6_h2LJxH-2RWFEfW5cP6o=")
os.environ.setdefault("POSTGRES_SERVER", "localhost")
os.environ.setdefault("POSTGRES_USER", "postgres")
os.environ.setdefault("POSTGRES_PASSWORD", "postgres")
os.environ.setdefault("POSTGRES_DB", "defexhunter_db")
os.environ.setdefault("POSTGRES_PORT", "5432")
os.environ.setdefault("FRONTEND_URL", "http://localhost:5173")
os.environ.setdefault("LLM_API_KEY", "unit-test-key")
os.environ.setdefault("OLLAMA_BASE_URL", "http://localhost:11434")
os.environ.setdefault("OLLAMA_MODEL", "unit-test-model")


@pytest.fixture(autouse=True)
def clean_database():
    """Override the integration-test DB cleanup fixture for unit tests."""
    yield
