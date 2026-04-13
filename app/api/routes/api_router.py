from fastapi import APIRouter

# Import routers from modules
from services.diagram_validation import router as diagram_validation_router
# Example: from app.modules.users.router import router as users_router
from app.api.routes.sca import router as sca_router
from app.api.routes.ml import router as ml_router
from app.api.routes.fl import router as fl_router
from services.auth.routes.auth import router as auth_router
from services.project.routes.project import router as project_router

api_router = APIRouter()

# Register module routers
api_router.include_router(diagram_validation_router)
# api_router.include_router(users_router, prefix="/users", tags=["Users"])
api_router.include_router(auth_router, prefix="/auth", tags=["Auth"])
api_router.include_router(project_router, prefix="/projects", tags=["Projects"])

api_router.include_router(sca_router, prefix="/sca", tags=["SCA"])
api_router.include_router(ml_router, prefix="/ml", tags=["ML Predictions"])
api_router.include_router(fl_router, prefix="/fl", tags=["Fuzzy Logic Risk Assessment"])
