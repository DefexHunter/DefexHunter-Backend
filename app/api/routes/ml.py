"""Root-app ML routes backed by the in-process ML module."""

from fastapi import APIRouter

from app.modules.defect_prediction.api import router as defect_prediction_router

router = APIRouter()
router.include_router(defect_prediction_router)
