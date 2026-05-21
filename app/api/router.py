from fastapi import APIRouter

from app.modules.auth.api import router as auth_router
from app.modules.defect_prediction.api import router as defect_prediction_router
from app.modules.fuzzy_logic.api import router as fuzzy_logic_router
from app.modules.projects.api import router as projects_router
from app.modules.scans.api import router as scans_router
from services.diagram_validation.routes.routes import router as diagram_validation_router
from services.requirements_analysis.app.api.routes.api_router import api_router as requirements_api_router

api_router = APIRouter()
api_router.include_router(diagram_validation_router)
api_router.include_router(auth_router, prefix="/auth", tags=["Auth"])
api_router.include_router(projects_router, prefix="/projects", tags=["Projects"])
api_router.include_router(scans_router, prefix="/sca", tags=["Scans"])
api_router.include_router(
    defect_prediction_router,
    prefix="/ml",
    tags=["Defect Prediction"],
)
api_router.include_router(
    fuzzy_logic_router,
    prefix="/fl",
    tags=["Fuzzy Logic"],
)
api_router.include_router(
    requirements_api_router,
    tags=["Requirements Analysis"],
)
