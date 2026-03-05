from fastapi import APIRouter

from .sca import router as sca_router

api_router = APIRouter()

api_router.include_router(sca_router, prefix="/sca", tags=["Static Code Analysis"])
