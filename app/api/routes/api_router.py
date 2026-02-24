from fastapi import APIRouter

from app.api.routes.sca import router as sca_router
from services.auth.routes.auth import router as auth_router

api_router = APIRouter()

# Register module routers
api_router.include_router(auth_router, prefix="/auth", tags=["Auth"])

api_router.include_router(sca_router, prefix="/sca", tags=["SCA"])
