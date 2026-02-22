from fastapi import APIRouter

# Import routers from modules
from services.diagram_validation import router as diagram_validation_router
# Example: from app.modules.users.router import router as users_router

api_router = APIRouter()

# Register module routers
api_router.include_router(diagram_validation_router)
# api_router.include_router(users_router, prefix="/users", tags=["Users"])
