import re
import uuid
import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.reports.csv_exporter import generate_combined_csv
from app.modules.reports.docx_generator import generate_combined_docx
from app.modules.reports.pdf_generator import generate_combined_pdf
from app.modules.reports.service import build_combined_report

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get(
    "/projects/{project_id}/combined/export",
    summary="Export the combined report as PDF, DOCX, or CSV",
)
async def export_combined_report(
    project_id: uuid.UUID,
    format: str = "pdf",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    export_format = format.lower().strip()
    exporters = {
        "pdf": (generate_combined_pdf, "application/pdf"),
        "docx": (
            generate_combined_docx,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        "csv": (generate_combined_csv, "text/csv"),
    }
    if export_format not in exporters:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported report format. Supported: pdf, docx, csv.",
        )

    report = await build_combined_report(
        db=db,
        current_user=current_user,
        project_id=project_id,
    )
    filename = _filename(f"{_repo_name(report.project)}-report")
    generator, media_type = exporters[export_format]
    try:
        content = generator(report)
    except Exception as exc:
        logger.exception("Failed to generate %s report for project %s", export_format, project_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Report generation failed.",
        ) from exc
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}.{export_format}"'
        },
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
