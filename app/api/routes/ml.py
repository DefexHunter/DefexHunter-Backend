"""Root-app ML routes backed by the in-process ML module."""

from fastapi import APIRouter

from services.ml.app.api.routes.api_router import api_router as ml_api_router

router = APIRouter()
router.include_router(ml_api_router)
