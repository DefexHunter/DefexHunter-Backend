"""Root-app requirements routes backed by the in-process requirements module."""

from fastapi import APIRouter

from app.modules.textual_analysis.api import router as textual_analysis_router

router = APIRouter()
router.include_router(textual_analysis_router)
