from typing import List, Union

from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", case_sensitive=True, extra="ignore"
    )

    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "DefexHunter SCA"
    VERSION: str = "0.1.0"

    SECRET_KEY: str = "change-me-in-production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8

    BACKEND_CORS_ORIGINS: List[AnyHttpUrl] = []

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> Union[List[str], str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, (list, str)):
            return v
        raise ValueError(v)

    POSTGRES_SERVER: str = "sca-db"
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "sca_db"
    POSTGRES_PORT: int = 5432

    @property
    def async_database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    GITHUB_TOKEN: str = ""
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen3-coder:480b-cloud"

    CODEQL_THREADS: int = 0    # 0 = use all available cores
    CODEQL_RAM: int = 6144     # MB

    LLM_MAX_WORKERS: int = 10  # max concurrent LLM requests (semaphore size)
    LLM_MAX_TOKENS: int = 600  # max output tokens per LLM response

    SCA_WORKSPACE_DIR: str = "/data/sca/workspaces"
    SCA_DB_CACHE_DIR: str = "/data/sca/codeql-db-cache"
    SCA_RESULT_CACHE_DIR: str = "/data/sca/result-cache"
    SCA_COMMON_CACHE_DIR: str = "/data/sca/common-cache"
    SCA_LLM_CACHE_DIR: str = "/data/sca/llm-cache"
    SCA_CODEQL_CONFIG_PATH: str = "/data/sca/codeql-config.yml"
    SCA_CODEQL_PATHS_IGNORE: str = (
        "**/.git/**,"
        "**/node_modules/**,"
        "**/.venv/**,"
        "**/venv/**,"
        "**/env/**,"
        "**/__pycache__/**,"
        "**/.pytest_cache/**,"
        "**/.mypy_cache/**,"
        "**/.tox/**,"
        "**/dist/**,"
        "**/build/**,"
        "**/coverage/**,"
        "**/target/**"
    )
    CODEQL_ROOT: str = "/opt/codeql"
    CODEQL_PACKS_DIR: str = "/opt/codeql-packs"
    SCA_MAX_PARALLEL_CODEQL: int = 1
    SCA_ENABLE_GITHUB_DB_DOWNLOAD: bool = False
    SCA_LLM_CACHE_ENABLED: bool = True
    SCA_MANAGE_SCHEMA_AT_STARTUP: bool = True


settings = Settings()
