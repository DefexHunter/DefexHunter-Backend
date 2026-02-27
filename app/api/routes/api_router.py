from fastapi import APIRouter

from services.auth.routes.auth import router as auth_router
from services.project.routes.project import router as project_router

api_router = APIRouter()

# Register module routers
api_router.include_router(auth_router, prefix="/auth", tags=["Auth"])
api_router.include_router(project_router, prefix="/projects", tags=["Projects"])
