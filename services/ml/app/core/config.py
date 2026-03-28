from typing import List, Tuple, Union

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", case_sensitive=True, extra="ignore"
    )

    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "DefexHunter ML"
    VERSION: str = "0.1.0"

    # Path to the ensemble pickle bundle (v1.pkl), relative to the working dir
    ENSEMBLE_PATH: str = "model/v1.pkl"

    # Ensemble weights for (RandomForest, XGBoost, SVM).
    # Stored as a comma-separated string in .env, e.g. "2,3,1"
    ENSEMBLE_WEIGHTS: str = "1,1,1"

    BACKEND_CORS_ORIGINS: List[str] = []

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, list):
            return v
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return []
            if v.startswith("["):
                import json
                return json.loads(v)
            return [i.strip() for i in v.split(",") if i.strip()]
        raise ValueError(v)

    @property
    def ensemble_weights_tuple(self) -> Tuple[float, float, float]:
        """Parse ENSEMBLE_WEIGHTS string into a (w_rf, w_xgb, w_svm) tuple."""
        parts = [float(x.strip()) for x in self.ENSEMBLE_WEIGHTS.split(",")]
        if len(parts) != 3:
            raise ValueError(
                f"ENSEMBLE_WEIGHTS must be three comma-separated numbers, got: '{self.ENSEMBLE_WEIGHTS}'"
            )
        return (parts[0], parts[1], parts[2])


settings = Settings()
