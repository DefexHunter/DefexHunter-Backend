"""Persistence helpers for project-scoped requirements analyses."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.textual_analysis.models import RequirementAnalysis


async def get_active_for_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
) -> RequirementAnalysis | None:
    result = await db.execute(
        select(RequirementAnalysis)
        .where(
            RequirementAnalysis.project_id == project_id,
            RequirementAnalysis.commit_sha == commit_sha,
            RequirementAnalysis.is_active.is_(True),
            RequirementAnalysis.status == "completed",
        )
        .order_by(RequirementAnalysis.updated_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def save_success(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    file_name: str,
    result_json: dict,
) -> RequirementAnalysis:
    now = datetime.now(timezone.utc)
    await db.execute(
        update(RequirementAnalysis)
        .where(
            RequirementAnalysis.project_id == project_id,
            RequirementAnalysis.commit_sha == commit_sha,
            RequirementAnalysis.is_active.is_(True),
        )
        .values(is_active=False, updated_at=now)
    )
    analysis = RequirementAnalysis(
        project_id=project_id,
        commit_sha=commit_sha,
        file_name=file_name,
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
    file_name: str,
    error_message: str,
) -> RequirementAnalysis:
    now = datetime.now(timezone.utc)
    analysis = RequirementAnalysis(
        project_id=project_id,
        commit_sha=commit_sha,
        file_name=file_name,
        status="failed",
        error_message=error_message,
        is_active=False,
        created_at=now,
        updated_at=now,
    )
    db.add(analysis)
    await db.flush()
    return analysis
