"""Root-app requirements routes backed by the in-process requirements module."""

from fastapi import APIRouter

from services.requirements_analysis.app.api.routes.api_router import (
    api_router as requirements_api_router,
)

router = APIRouter()
router.include_router(requirements_api_router)
