import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr

from services.auth.models.user import UserRole


class UserRead(BaseModel):
    id: uuid.UUID
    email: EmailStr
    first_name: str | None = None
    last_name: str | None = None
    role: UserRole
    github_id: int | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class UserCreate(BaseModel):
    email: EmailStr
    password: str

