"""Root-app FL routes backed by the in-process FL module."""

from fastapi import APIRouter

from app.modules.fuzzy_logic.api import router as fuzzy_logic_router
from services.fl.app.core.config import settings as fl_settings

router = APIRouter()
router.include_router(fuzzy_logic_router)


@router.get("/health", summary="FL health")
async def health_check():
    return {
        "status": "ok",
        "version": fl_settings.VERSION,
        "engine_loaded": True,
    }
