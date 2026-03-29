import uuid
from datetime import datetime

from pydantic import BaseModel

from services.auth.models.user import UserRole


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
