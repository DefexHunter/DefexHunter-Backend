"""Dashboard API routes."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.dashboard.schemas import DashboardProjectsResponse
from app.modules.dashboard.service import list_dashboard_projects

router = APIRouter()


@router.get(
    "/projects",
    response_model=DashboardProjectsResponse,
    summary="Return dashboard-ready workflow summaries for all user projects",
)
async def get_dashboard_projects(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardProjectsResponse:
    return await list_dashboard_projects(db=db, current_user=current_user)
