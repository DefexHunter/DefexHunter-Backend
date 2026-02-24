from fastapi import APIRouter

from app.api.routes.sca import router as sca_router

api_router = APIRouter()

api_router.include_router(sca_router, prefix="/sca", tags=["SCA"])
