from fastapi import APIRouter

from .fl import router as fl_router

api_router = APIRouter()

api_router.include_router(fl_router, prefix="/fl", tags=["Fuzzy Logic Risk Assessment"])
