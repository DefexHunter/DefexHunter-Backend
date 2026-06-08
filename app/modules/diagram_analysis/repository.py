"""Persistence helpers for project-scoped diagram analyses."""

import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.diagram_analysis.models import DiagramAnalysis


def artifact_key(name: str) -> str:
    normalized = re.sub(r"\s+", " ", name.strip().lower())
    normalized = re.sub(r"[^a-z0-9._ -]+", "", normalized)
    return normalized or "diagram"


async def list_active_for_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
) -> list[DiagramAnalysis]:
    result = await db.execute(
        select(DiagramAnalysis)
        .where(
            DiagramAnalysis.project_id == project_id,
            DiagramAnalysis.commit_sha == commit_sha,
            DiagramAnalysis.is_active.is_(True),
            DiagramAnalysis.status == "completed",
        )
        .order_by(DiagramAnalysis.diagram_name)
    )
    return list(result.scalars().all())


async def save_success(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    diagram_name: str,
    diagram_type: str | None,
    format: str | None,
    result_json: dict,
) -> DiagramAnalysis:
    key = artifact_key(diagram_name)
    now = datetime.now(timezone.utc)
    await db.execute(
        update(DiagramAnalysis)
        .where(
            DiagramAnalysis.project_id == project_id,
            DiagramAnalysis.commit_sha == commit_sha,
            DiagramAnalysis.artifact_key == key,
            DiagramAnalysis.is_active.is_(True),
        )
        .values(is_active=False, updated_at=now)
    )
    analysis = DiagramAnalysis(
        project_id=project_id,
        commit_sha=commit_sha,
        diagram_name=diagram_name,
        artifact_key=key,
        diagram_type=diagram_type,
        format=format,
        status="completed",
        result_json=result_json,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db.add(analysis)
    await db.flush()
    return analysis


async def save_failed(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    diagram_name: str,
    error_message: str,
    diagram_type: str | None = None,
    format: str | None = None,
) -> DiagramAnalysis:
    now = datetime.now(timezone.utc)
    analysis = DiagramAnalysis(
        project_id=project_id,
        commit_sha=commit_sha,
        diagram_name=diagram_name,
        artifact_key=artifact_key(diagram_name),
        diagram_type=diagram_type,
        format=format,
        status="failed",
        error_message=error_message,
        is_active=False,
        created_at=now,
        updated_at=now,
    )
    db.add(analysis)
    await db.flush()
    return analysis
