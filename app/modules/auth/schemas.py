import uuid
from datetime import datetime

from pydantic import BaseModel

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


class TokenExchangeRequest(BaseModel):
    code: str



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


class UserUpdate(BaseModel):
    username: str | None = None
    profile_picture_url: str | None = None


class PasswordUpdate(BaseModel):
    current_password: str
    new_password: str
