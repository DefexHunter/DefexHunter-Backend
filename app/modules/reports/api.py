import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.reports.csv_exporter import generate_combined_csv
from app.modules.reports.docx_generator import generate_combined_docx
from app.modules.reports.pdf_generator import generate_combined_pdf
from app.modules.reports.schemas import CombinedReport
from app.modules.reports.service import build_combined_report

router = APIRouter()


@router.get(
    "/projects/{project_id}/combined",
    response_model=CombinedReport,
    summary="Generate a combined report preview",
)
async def get_combined_report(
    project_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the combined report as JSON."""
    return await build_combined_report(
        db=db,
        current_user=current_user,
        project_id=project_id,
        prediction_service=request.app.state.prediction_service,
    )


@router.get(
    "/projects/{project_id}/combined/export",
    summary="Export the combined report as PDF, DOCX, or CSV",
)
async def export_combined_report(
    project_id: uuid.UUID,
    request: Request,
    format: str = "pdf",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    report = await build_combined_report(
        db=db,
        current_user=current_user,
        project_id=project_id,
        prediction_service=request.app.state.prediction_service,
    )
    export_format = format.lower().strip()
    filename = _filename(f"{_repo_name(report.project)}-report")

    if export_format == "pdf":
        return Response(
            content=generate_combined_pdf(report),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'},
        )
    if export_format == "docx":
        return Response(
            content=generate_combined_docx(report),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{filename}.docx"'},
        )
    if export_format == "csv":
        return Response(
            content=generate_combined_csv(report),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}.csv"'},
        )

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported report format. Supported: pdf, docx, csv.",
    )


def _filename(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-")
    return normalized or "report"


def _repo_name(project: dict) -> str:
    repo_full_name = str(project.get("repo_full_name") or "").strip().rstrip("/")
    if repo_full_name:
        repo_path = re.sub(r"^https?://", "", repo_full_name)
        repo_path = re.sub(r"^github\.com/", "", repo_path, flags=re.IGNORECASE)
        repo_name = repo_path.split("/")[-1].removesuffix(".git").strip()
        if repo_name:
            return repo_name

    return str(project.get("name") or "project").strip()
