import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.reports.csv_exporter import generate_csv
from app.modules.reports.pdf_generator import generate_pdf
from app.modules.reports.schemas import ProjectReport
from app.modules.reports.service import build_project_report

router = APIRouter()


@router.get(
    "/projects/{project_id}",
    response_model=ProjectReport,
    summary="Generate a structured project report preview",
)
async def get_project_report(
    project_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await build_project_report(
        db=db,
        current_user=current_user,
        project_id=project_id,
        prediction_service=request.app.state.prediction_service,
    )


@router.get(
    "/projects/{project_id}/export",
    summary="Export a project report as PDF, JSON, or CSV",
)
async def export_project_report(
    project_id: uuid.UUID,
    request: Request,
    format: str = "pdf",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    report = await build_project_report(
        db=db,
        current_user=current_user,
        project_id=project_id,
        prediction_service=request.app.state.prediction_service,
    )
    export_format = format.lower().strip()
    filename = _filename(report.project.get("name") or "project-report")

    if export_format == "json":
        return Response(
            content=report.model_dump_json(indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}.json"'},
        )
    if export_format == "csv":
        return Response(
            content=generate_csv(report),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}.csv"'},
        )
    if export_format == "pdf":
        return Response(
            content=generate_pdf(report),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'},
        )

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported report format. Supported: pdf, json, csv.",
    )


def _filename(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-")
    return normalized or "project-report"
