from fastapi import APIRouter

from app.modules.auth.api import router as auth_router
from app.modules.dashboard.api import router as dashboard_router
from app.modules.defect_prediction.api import router as defect_prediction_router
from app.modules.diagram_analysis.api import router as diagram_analysis_router
from app.modules.fuzzy_logic.api import router as fuzzy_logic_router
from app.modules.projects.api import router as projects_router
from app.modules.reports.api import router as reports_router
from app.modules.scans.api import router as scans_router
from app.modules.textual_analysis.api import router as textual_analysis_router

api_router = APIRouter()
api_router.include_router(diagram_analysis_router)
api_router.include_router(auth_router, prefix="/auth", tags=["Auth"])
api_router.include_router(dashboard_router, prefix="/dashboard", tags=["Dashboard"])
api_router.include_router(projects_router, prefix="/projects", tags=["Projects"])
api_router.include_router(reports_router, prefix="/reports", tags=["Reports"])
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
    textual_analysis_router,
    tags=["Requirements Analysis"],
)
