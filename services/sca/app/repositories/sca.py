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
    branch: Optional[str] = None,
    commit_sha: Optional[str] = None,
    user_id: Optional[uuid.UUID] = None,
    project_id: Optional[uuid.UUID] = None,
) -> ScanAnalysis:
    scan = ScanAnalysis(
        source=source,
        source_type=source_type,
        language=language,
        enable_llm=enable_llm,
        branch=branch,
        commit_sha=commit_sha,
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


async def get_reusable_scan(
    session: AsyncSession,
    *,
    source: str,
    source_type: str,
    language: Optional[str],
    enable_llm: bool,
    branch: Optional[str],
    commit_sha: Optional[str],
) -> Optional[ScanAnalysis]:
    if not commit_sha:
        return None

    query = (
        select(ScanAnalysis)
        .where(
            ScanAnalysis.source == source,
            ScanAnalysis.source_type == source_type,
            ScanAnalysis.enable_llm == enable_llm,
            ScanAnalysis.branch == branch,
            ScanAnalysis.commit_sha == commit_sha,
            ScanAnalysis.status.in_(
                (
                    "queued",
                    "fetching",
                    "detecting",
                    "db_resolving",
                    "db_creating",
                    "analyzing",
                    "parsing",
                    "risk_ready",
                    "llm_enriching",
                    "completed",
                )
            ),
        )
        .order_by(ScanAnalysis.created_at.desc())
        .limit(1)
    )
    if language:
        query = query.where(ScanAnalysis.language == language)

    result = await session.execute(query)
    return result.scalar_one_or_none()


async def update_scan_status(
    session: AsyncSession,
    scan_id: uuid.UUID,
    *,
    status: str,
    progress: Optional[str] = None,
    language: Optional[str] = None,
    started_at: Optional[datetime] = None,
    cache_metadata: Optional[dict] = None,
) -> None:
    values: dict[str, Any] = {"status": status}
    if progress is not None:
        values["progress"] = progress
    if language is not None:
        values["language"] = language
    if started_at is not None:
        values["started_at"] = started_at
    if cache_metadata is not None:
        values["cache_metadata"] = cache_metadata

    await session.execute(
        update(ScanAnalysis).where(ScanAnalysis.id == scan_id).values(**values)
    )
    await session.commit()


async def update_scan_risk_ready(
    session: AsyncSession,
    scan_id: uuid.UUID,
    *,
    total_issues: int,
    statistics: dict,
    fuzzy_inputs: dict,
    issues: list,
    cache_metadata: Optional[dict] = None,
) -> None:
    now = datetime.now(timezone.utc)
    values: dict[str, Any] = {
        "status": "risk_ready",
        "progress": "Risk inputs ready; LLM enrichment is running.",
        "total_issues": total_issues,
        "statistics": statistics,
        "fuzzy_inputs": fuzzy_inputs,
        "issues": issues,
        "risk_ready_at": now,
    }
    if cache_metadata is not None:
        values["cache_metadata"] = cache_metadata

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
    cache_metadata: Optional[dict] = None,
    error_message: Optional[str] = None,
) -> None:
    now = datetime.now(timezone.utc)
    values: dict[str, Any] = {
        "status": "completed",
        "progress": "Done",
        "total_issues": total_issues,
        "statistics": statistics,
        "fuzzy_inputs": fuzzy_inputs,
        "issues": issues,
        "error_message": error_message,
        "llm_completed_at": now,
        "completed_at": now,
    }
    if cache_metadata is not None:
        values["cache_metadata"] = cache_metadata

    await session.execute(
        update(ScanAnalysis)
        .where(ScanAnalysis.id == scan_id)
        .values(**values)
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
