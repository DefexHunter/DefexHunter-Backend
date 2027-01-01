"""Root-app data access for scan analyses."""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.projects.events import project_changed
from app.modules.projects.progress import clear_failure
from app.modules.scans.models import ScanAnalysis


async def create_scan(
    session: AsyncSession,
    *,
    source: str,
    source_type: str,
    language: str | None,
    enable_llm: bool,
    branch: str | None = None,
    commit_sha: str | None = None,
    user_id: uuid.UUID | None = None,
    project_id: uuid.UUID,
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
    clear_failure(project_id, "risk")
    await project_changed(scan.project_id)
    return scan


async def get_scan(session: AsyncSession, scan_id: uuid.UUID) -> ScanAnalysis | None:
    result = await session.execute(select(ScanAnalysis).where(ScanAnalysis.id == scan_id))
    return result.scalar_one_or_none()


async def get_latest_scan_by_project(
    session: AsyncSession,
    project_id: uuid.UUID,
) -> ScanAnalysis | None:
    result = await session.execute(
        select(ScanAnalysis)
        .where(ScanAnalysis.project_id == project_id)
        .order_by(desc(ScanAnalysis.created_at))
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_latest_scan_by_project_statuses(
    session: AsyncSession,
    project_id: uuid.UUID,
    statuses: set[str],
    *,
    commit_sha: str | None = None,
) -> ScanAnalysis | None:
    query = select(ScanAnalysis).where(
        ScanAnalysis.project_id == project_id,
        ScanAnalysis.status.in_(statuses),
    )
    if commit_sha:
        query = query.where(ScanAnalysis.commit_sha == commit_sha)

    result = await session.execute(
        query.order_by(desc(ScanAnalysis.created_at)).limit(1)
    )
    return result.scalar_one_or_none()


async def get_reusable_scan(
    session: AsyncSession,
    *,
    source: str,
    source_type: str,
    language: str | None,
    enable_llm: bool,
    branch: str | None,
    commit_sha: str | None,
) -> ScanAnalysis | None:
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


async def _update_scan(
    session: AsyncSession,
    scan_id: uuid.UUID,
    values: dict[str, Any],
) -> None:
    project_id = await session.scalar(
        update(ScanAnalysis)
        .where(ScanAnalysis.id == scan_id)
        .values(**values)
        .returning(ScanAnalysis.project_id)
    )
    await session.commit()
    await project_changed(project_id)


async def update_scan_status(
    session: AsyncSession,
    scan_id: uuid.UUID,
    *,
    status: str,
    progress: str | None = None,
    language: str | None = None,
    started_at: datetime | None = None,
    cache_metadata: dict | None = None,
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

    await _update_scan(session, scan_id, values)


async def update_scan_risk_ready(
    session: AsyncSession,
    scan_id: uuid.UUID,
    *,
    total_issues: int,
    statistics: dict,
    fuzzy_inputs: dict,
    issues: list,
    cache_metadata: dict | None = None,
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

    await _update_scan(session, scan_id, values)


async def update_scan_results(
    session: AsyncSession,
    scan_id: uuid.UUID,
    *,
    total_issues: int,
    statistics: dict,
    fuzzy_inputs: dict,
    issues: list,
    cache_metadata: dict | None = None,
    error_message: str | None = None,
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
        "error_details": None,
        "llm_completed_at": now,
        "completed_at": now,
    }
    if cache_metadata is not None:
        values["cache_metadata"] = cache_metadata

    await _update_scan(session, scan_id, values)


async def update_scan_failed(
    session: AsyncSession,
    scan_id: uuid.UUID,
    *,
    error_message: str,
    error_details: dict[str, Any] | None = None,
) -> None:
    now = datetime.now(timezone.utc)
    await _update_scan(
        session,
        scan_id,
        {
            "status": "failed",
            "progress": None,
            "error_message": error_message,
            "error_details": error_details,
            "completed_at": now,
        },
    )


async def close_interrupted_scans(session: AsyncSession) -> None:
    """Finish scans left unfinished by a previous process. Call only at startup."""
    now = datetime.now(timezone.utc)
    # Their findings are already saved; only the AI explanations are missing.
    await session.execute(
        update(ScanAnalysis)
        .where(ScanAnalysis.status.in_(("risk_ready", "llm_enriching")))
        .values(
            status="completed",
            progress="Done",
            error_message="AI explanations were interrupted by a server restart.",
            completed_at=now,
        )
    )
    await session.execute(
        update(ScanAnalysis)
        .where(ScanAnalysis.status.not_in(("completed", "failed")))
        .values(
            status="failed",
            progress=None,
            error_message="The scan was interrupted by a server restart.",
            completed_at=now,
        )
    )
    await session.commit()


async def clone_scan(
    session: AsyncSession,
    *,
    original_scan: ScanAnalysis,
    new_project_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
) -> ScanAnalysis:
    """Clones a completed or risk-ready scan's results for a new project."""
    cloned_scan = ScanAnalysis(
        id=uuid.uuid4(),
        user_id=user_id or original_scan.user_id,
        project_id=new_project_id,
        source=original_scan.source,
        source_type=original_scan.source_type,
        language=original_scan.language,
        enable_llm=original_scan.enable_llm,
        branch=original_scan.branch,
        commit_sha=original_scan.commit_sha,
        status=original_scan.status,
        progress=original_scan.progress,
        total_issues=original_scan.total_issues,
        statistics=original_scan.statistics,
        fuzzy_inputs=original_scan.fuzzy_inputs,
        issues=original_scan.issues,
        error_message=original_scan.error_message,
        error_details=original_scan.error_details,
        started_at=original_scan.started_at,
        risk_ready_at=original_scan.risk_ready_at,
        llm_completed_at=original_scan.llm_completed_at,
        completed_at=original_scan.completed_at,
        cache_metadata={
            "cache_hit": True,
            "db_source": "cloned_scan",
            "cloned_from_scan_id": str(original_scan.id),
        },
    )
    session.add(cloned_scan)
    await session.commit()
    await session.refresh(cloned_scan)
    await project_changed(cloned_scan.project_id)
    return cloned_scan

