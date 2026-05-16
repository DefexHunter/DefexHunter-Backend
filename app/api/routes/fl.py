"""Root-app FL routes backed by the in-process FL module."""

from fastapi import APIRouter

from services.fl.app.api.routes.api_router import api_router as fl_api_router
from services.fl.app.core.config import settings as fl_settings

router = APIRouter()
router.include_router(fl_api_router)


@router.get("/health", summary="FL health")
async def health_check():
    return {
        "status": "ok",
        "version": fl_settings.VERSION,
        "engine_loaded": True,
    }
