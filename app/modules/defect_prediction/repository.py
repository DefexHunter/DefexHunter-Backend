"""Persistence helpers for cached project defect prediction results."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.defect_prediction.models import DefectPredictionAnalysis


async def get_for_project_commit(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
) -> DefectPredictionAnalysis | None:
    result = await db.execute(
        select(DefectPredictionAnalysis).where(
            DefectPredictionAnalysis.project_id == project_id,
            DefectPredictionAnalysis.commit_sha == commit_sha,
        )
    )
    return result.scalar_one_or_none()


async def get_latest_for_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
) -> DefectPredictionAnalysis | None:
    result = await db.execute(
        select(DefectPredictionAnalysis)
        .where(DefectPredictionAnalysis.project_id == project_id)
        .order_by(DefectPredictionAnalysis.updated_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def upsert_for_project_commit(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    result_json: dict,
) -> DefectPredictionAnalysis:
    existing = await get_for_project_commit(
        db,
        project_id=project_id,
        commit_sha=commit_sha,
    )
    now = datetime.now(timezone.utc)
    total_files = int(result_json.get("total_files") or 0)
    defective_files = int(result_json.get("defective_files") or 0)
    defect_ratio = float(result_json.get("defect_ratio") or 0.0)

    if existing:
        existing.total_files = total_files
        existing.defective_files = defective_files
        existing.defect_ratio = defect_ratio
        existing.result_json = result_json
        existing.updated_at = now
        await db.flush()
        return existing

    analysis = DefectPredictionAnalysis(
        project_id=project_id,
        commit_sha=commit_sha,
        total_files=total_files,
        defective_files=defective_files,
        defect_ratio=defect_ratio,
        result_json=result_json,
        created_at=now,
        updated_at=now,
    )
    db.add(analysis)
    await db.flush()
    return analysis
