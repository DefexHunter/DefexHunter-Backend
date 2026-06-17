"""Persistence helpers for cached fuzzy logic project analyses."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.fuzzy_logic.models import FuzzyLogicAnalysis

NO_SCAN_CACHE_KEY = "no-scan"


def scan_cache_key(scan_id: str | None) -> str:
    return scan_id or NO_SCAN_CACHE_KEY


async def get_for_project_snapshot(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    scan_id: str | None,
) -> FuzzyLogicAnalysis | None:
    result = await db.execute(
        select(FuzzyLogicAnalysis).where(
            FuzzyLogicAnalysis.project_id == project_id,
            FuzzyLogicAnalysis.commit_sha == commit_sha,
            FuzzyLogicAnalysis.scan_cache_key == scan_cache_key(scan_id),
        )
    )
    return result.scalar_one_or_none()


async def get_latest_for_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    scan_id: str | None = None,
) -> FuzzyLogicAnalysis | None:
    conditions = [
        FuzzyLogicAnalysis.project_id == project_id,
        FuzzyLogicAnalysis.commit_sha == commit_sha,
    ]
    if scan_id is not None:
        conditions.append(FuzzyLogicAnalysis.scan_cache_key == scan_cache_key(scan_id))

    result = await db.execute(
        select(FuzzyLogicAnalysis)
        .where(*conditions)
        .order_by(FuzzyLogicAnalysis.updated_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_latest_any_for_project(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
) -> FuzzyLogicAnalysis | None:
    result = await db.execute(
        select(FuzzyLogicAnalysis)
        .where(FuzzyLogicAnalysis.project_id == project_id)
        .order_by(FuzzyLogicAnalysis.updated_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def upsert_for_project_snapshot(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    commit_sha: str,
    scan_id: str | None,
    file_count: int,
    result_json: dict,
) -> FuzzyLogicAnalysis:
    existing = await get_for_project_snapshot(
        db,
        project_id=project_id,
        commit_sha=commit_sha,
        scan_id=scan_id,
    )
    now = datetime.now(timezone.utc)

    if existing:
        existing.file_count = file_count
        existing.result_json = result_json
        existing.updated_at = now
        await db.flush()
        return existing

    analysis = FuzzyLogicAnalysis(
        project_id=project_id,
        commit_sha=commit_sha,
        scan_id=scan_id,
        scan_cache_key=scan_cache_key(scan_id),
        file_count=file_count,
        result_json=result_json,
        created_at=now,
        updated_at=now,
    )
    db.add(analysis)
    await db.flush()
    return analysis
