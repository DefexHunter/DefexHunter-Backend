import uuid
from datetime import datetime

from pydantic import BaseModel

from services.auth.models.user import UserRole


class UserRead(BaseModel):
    id: uuid.UUID
    username: str
    role: UserRole
    github_id: int | None = None
    created_at: datetime

    model_config = {"from_attributes": True}



