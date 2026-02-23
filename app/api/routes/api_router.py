from fastapi import APIRouter

from services.auth.routes.auth import router as auth_router

api_router = APIRouter()

# Register module routers
api_router.include_router(auth_router, prefix="/auth", tags=["Auth"])
