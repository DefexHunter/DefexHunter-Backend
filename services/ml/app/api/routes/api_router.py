from fastapi import APIRouter

from .ml import router as ml_router

api_router = APIRouter()

api_router.include_router(ml_router, prefix="/ml", tags=["ML Predictions"])
