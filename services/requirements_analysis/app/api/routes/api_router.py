"""Main API router registration."""

from fastapi import APIRouter
from . import requirements

api_router = APIRouter()

api_router.include_router(
    requirements.router,
    prefix="/requirements",
    tags=["Requirements Analysis"]
)