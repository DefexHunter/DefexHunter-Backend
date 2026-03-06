"""Metrics repository — DB access for FileMetrics rows."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from services.project.models.file_metrics import FileMetrics, ExtractionStatus


async def bulk_upsert(db: AsyncSession, rows: list[FileMetrics]) -> None:
    """Insert or replace FileMetrics rows (upsert on project+file+commit).

    On conflict (same project_id / file_path / commit_sha), updates all
    mutable columns so re-extraction is fully idempotent.
    Caller must commit.
    """
    if not rows:
        return

    values = [
        {
            "id": row.id,
            "project_id": row.project_id,
            "file_path": row.file_path,
            "commit_sha": row.commit_sha,
            "metrics_json": row.metrics_json,
            "function_metrics": row.function_metrics,
            "status": row.status,
            "error_message": row.error_message,
            "created_at": row.created_at or datetime.now(timezone.utc),
        }
        for row in rows
    ]

    stmt = pg_insert(FileMetrics).values(values)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_file_metrics_project_file_commit",
        set_={
            "metrics_json": stmt.excluded.metrics_json,
            "function_metrics": stmt.excluded.function_metrics,
            "status": stmt.excluded.status,
            "error_message": stmt.excluded.error_message,
        },
    )
    await db.execute(stmt)


async def get_by_project(
    db: AsyncSession, project_id: uuid.UUID,
) -> list[FileMetrics]:
    """Return all FileMetrics rows for a project, ordered by file_path."""
    result = await db.execute(
        select(FileMetrics)
        .where(FileMetrics.project_id == project_id)
        .order_by(FileMetrics.file_path)
    )
    return list(result.scalars().all())


async def get_status_counts(
    db: AsyncSession, project_id: uuid.UUID,
) -> dict[str, int]:
    """Return counts of each ExtractionStatus value for a project's file_metrics rows.

    Uses a single SQL GROUP BY query so only status values (not JSONB payloads)
    are transferred from the database.
    """
    result = await db.execute(
        select(FileMetrics.status, func.count().label("n"))
        .where(FileMetrics.project_id == project_id)
        .group_by(FileMetrics.status)
    )

    # Seed all statuses at 0 so callers always get every key regardless of
    # whether any rows exist for that status yet.
    counts: dict[str, int] = {s.value: 0 for s in ExtractionStatus}
    total = 0
    for status_val, n in result.all():
        counts[status_val.value] = n
        total += n
    counts["total"] = total
    return counts


async def delete_by_project(db: AsyncSession, project_id: uuid.UUID) -> None:
    """Delete all FileMetrics for a project. Caller must commit."""
    await db.execute(
        delete(FileMetrics).where(FileMetrics.project_id == project_id)
    )

