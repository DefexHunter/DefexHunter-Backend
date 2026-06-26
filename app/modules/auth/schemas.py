import uuid
from datetime import datetime

from pydantic import BaseModel, model_validator

from app.modules.auth.models import UserRole


class SignupRequest(BaseModel):
    username: str
    password: str


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


class AuthMessage(BaseModel):
    detail: str


class GitHubAuthUrlResponse(BaseModel):
    authorization_url: str


class OAuthResultRequest(BaseModel):
    code: str


TokenExchangeRequest = OAuthResultRequest



class AccessTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserRead(BaseModel):
    id: uuid.UUID
    username: str
    role: UserRole
    github_id: int | None = None
    profile_picture_url: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}

    @model_validator(mode="after")
    def validate_profile_picture_exists(self) -> "UserRead":
        if self.profile_picture_url:
            from app.core.config import settings
            from pathlib import Path
            storage_dir = Path(settings.PROFILE_PICTURE_DIR)
            allowed_extensions = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
            exists = False
            for ext in allowed_extensions:
                if (storage_dir / f"{self.id}{ext}").is_file():
                    exists = True
                    break
            if not exists:
                self.profile_picture_url = None
        return self


class UserUpdate(BaseModel):
    username: str | None = None


class PasswordUpdate(BaseModel):
    current_password: str
    new_password: str
