from typing import List, Union
from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../../.env", "../../../.env"), case_sensitive=True, extra="ignore"
    )

    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "DefexHunter Requirements Analysis"
    VERSION: str = "0.1.0"

    # Security
    SECRET_KEY: str = "change-me-in-production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8

    # CORS
    BACKEND_CORS_ORIGINS: List[AnyHttpUrl] = []

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> Union[List[str], str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, (list, str)):
            return v
        raise ValueError(v)

    # Database (optional - for storing analysis history)
    POSTGRES_SERVER: str = "requirements-db"
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "requirements_db"
    POSTGRES_PORT: int = 5432

    @property
    def async_database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    # LLM API (GitHub Models / OpenAI-compatible)
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = "https://models.inference.ai.azure.com"
    LLM_MODEL: str = "gpt-4o"

    # File Processing Limits
    MAX_FILE_SIZE_MB: int = 25
    MAX_CONCURRENT_ANALYSES: int = 10

    # Rate Limiting (requests per minute)
    RATE_LIMIT: str = "10/minute"

    REQUIREMENTS_ANALYSIS_SERVICE_URL: str = "http://localhost:8002"


settings = Settings()
