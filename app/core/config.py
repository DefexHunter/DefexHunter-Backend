from typing import List, Union
from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", case_sensitive=True, extra="ignore"
    )

    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "DefexHunter"
    VERSION: str = "0.1.0"

    # Security / JWT
    SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15  # 15 minutes
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7  # 7 days

    # Frontend URL (used for OAuth redirects back to the frontend)
    # Trailing slash is stripped automatically via the validator below.
    FRONTEND_URL: str = "http://localhost:5173"

    @field_validator("FRONTEND_URL", mode="before")
    @classmethod
    def strip_frontend_url_slash(cls, v: str) -> str:
        return str(v).rstrip("/")

    # GitHub OAuth
    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: str = ""
    GITHUB_REDIRECT_URI: str = ""
    GITHUB_CONNECT_REDIRECT_URI: str = ""  # used when a logged-in user connects GitHub

    # Encryption key for GitHub token storage.
    # Supports both FERNET_KEY and ENCRYPTION_KEY env vars.
    FERNET_KEY: str = Field(
        default="",
        validation_alias=AliasChoices("FERNET_KEY", "ENCRYPTION_KEY"),
    )

    # Email / SMTP  (used for OTP delivery)
    MAIL_USERNAME: str = ""
    MAIL_PASSWORD: str = ""
    MAIL_FROM: str = ""
    MAIL_PORT: int = 587
    MAIL_SERVER: str = ""
    MAIL_FROM_NAME: str = "DefexHunter"
    MAIL_STARTTLS: bool = True
    MAIL_SSL_TLS: bool = False

    # OTP
    OTP_EXPIRE_MINUTES: int = 10  # how long a signup OTP is valid


    # CORS
    BACKEND_CORS_ORIGINS: List[str] = []

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            if v.startswith("["):
                import json
                return [
                    o.strip().rstrip("/")
                    for o in json.loads(v)
                    if str(o).strip()
                ]
            return [
                o.strip().rstrip("/")
                for o in v.split(",")
                if o.strip()
            ]
        if isinstance(v, list):
            return [
                str(o).strip().rstrip("/")
                for o in v
                if str(o).strip()
            ]
        raise ValueError(v)

    # Shared repository workspace for cloned repositories.
    # Layout: {REPO_WORKSPACE_DIR}/{owner}/{repo}/{branch}/
    REPO_WORKSPACE_DIR: str = "/data/repos"

    # Local storage for user-uploaded profile pictures
    PROFILE_PICTURE_DIR: str = "/data/profile_pictures"

    # Defect prediction
    ENSEMBLE_PATH: str = "model/v1.pkl"
    ENSEMBLE_WEIGHTS: str = "1,1,1"

    @property
    def ensemble_weights_tuple(self) -> tuple[float, float, float]:
        values = [item.strip() for item in self.ENSEMBLE_WEIGHTS.split(",")]
        if len(values) != 3:
            raise ValueError("ENSEMBLE_WEIGHTS must contain exactly 3 comma-separated numbers.")
        return (float(values[0]), float(values[1]), float(values[2]))

    # Requirements / textual analysis
    LLM_API_KEY: str = Field(
        default="",
        validation_alias=AliasChoices("HUGGINGFACE_API_KEY", "GEMINI_API_KEY", "LLM_API_KEY"),
    )
    LLM_BASE_URL: str = "https://generativelanguage.googleapis.com"
    LLM_MODEL: str = "Qwen/Qwen2.5-72B-Instruct"
    MAX_FILE_SIZE_MB: int = 25
    MAX_CONCURRENT_ANALYSES: int = 10
    RATE_LIMIT: str = "10/minute"

    # Shared SCA / static-analysis runtime settings
    GITHUB_TOKEN: str = ""
    OLLAMA_BASE_URL: str = "https://ollama.com"
    OLLAMA_MODEL: str = "qwen3-coder:480b-cloud"
    OLLAMA_API_KEY: str = ""

    CODEQL_THREADS: int = 0
    CODEQL_RAM: int = 6144
    LLM_MAX_WORKERS: int = 10
    LLM_MAX_TOKENS: int = 600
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

    # Postgres
    POSTGRES_SERVER: str
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    POSTGRES_PORT: int = 5432
    POSTGRES_SSL: bool = False
    DATABASE_URL: str | None = None

    @property
    def async_database_url(self) -> str:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        return f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"

settings = Settings()
