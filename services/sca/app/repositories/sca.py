"""Data-access layer for scan_analyses."""

import uuid
from datetime import datetime, timezone
from typing import Optional, Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.scan import ScanAnalysis


async def create_scan(
    session: AsyncSession,
    *,
    source: str,
    source_type: str,
    language: Optional[str],
    enable_llm: bool,
    user_id: Optional[uuid.UUID] = None,
    project_id: Optional[uuid.UUID] = None,
) -> ScanAnalysis:
    scan = ScanAnalysis(
        source=source,
        source_type=source_type,
        language=language,
        enable_llm=enable_llm,
        user_id=user_id,
        project_id=project_id,
        status="queued",
    )
    session.add(scan)
    await session.commit()
    await session.refresh(scan)
    return scan


async def get_scan(
    session: AsyncSession, scan_id: uuid.UUID
) -> Optional[ScanAnalysis]:
    result = await session.execute(
        select(ScanAnalysis).where(ScanAnalysis.id == scan_id)
    )
    return result.scalar_one_or_none()


async def update_scan_status(
    session: AsyncSession,
    scan_id: uuid.UUID,
    *,
    status: str,
    progress: Optional[str] = None,
    language: Optional[str] = None,
    started_at: Optional[datetime] = None,
) -> None:
    values: dict[str, Any] = {"status": status}
    if progress is not None:
        values["progress"] = progress
    if language is not None:
        values["language"] = language
    if started_at is not None:
        values["started_at"] = started_at

    await session.execute(
        update(ScanAnalysis).where(ScanAnalysis.id == scan_id).values(**values)
    )
    await session.commit()


async def update_scan_results(
    session: AsyncSession,
    scan_id: uuid.UUID,
    *,
    total_issues: int,
    statistics: dict,
    fuzzy_inputs: dict,
    issues: list,
    error_message: Optional[str] = None,
) -> None:
    now = datetime.now(timezone.utc)
    await session.execute(
        update(ScanAnalysis)
        .where(ScanAnalysis.id == scan_id)
        .values(
            status="completed",
            progress="Done",
            total_issues=total_issues,
            statistics=statistics,
            fuzzy_inputs=fuzzy_inputs,
            issues=issues,
            error_message=error_message,
            completed_at=now,
        )
    )
    await session.commit()


async def update_scan_failed(
    session: AsyncSession,
    scan_id: uuid.UUID,
    *,
    error_message: str,
) -> None:
    now = datetime.now(timezone.utc)
    await session.execute(
        update(ScanAnalysis)
        .where(ScanAnalysis.id == scan_id)
        .values(
            status="failed",
            progress=None,
            error_message=error_message,
            completed_at=now,
        )
    )
    await session.commit()
