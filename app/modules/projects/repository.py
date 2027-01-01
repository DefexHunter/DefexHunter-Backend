import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.metrics.models import ExtractionStatus, FileMetrics
from app.modules.projects.models import Project

EXTRACTION_INTERRUPTED = "Metrics extraction was interrupted by a server restart."


async def create(db: AsyncSession, project: Project) -> Project:
    db.add(project)
    await db.flush()
    await db.refresh(project)
    return project


async def get_by_id(
    db: AsyncSession,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Project | None:
    result = await db.execute(
        select(Project).where(
            Project.id == project_id,
            Project.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


async def list_by_user(db: AsyncSession, user_id: uuid.UUID) -> list[Project]:
    result = await db.execute(
        select(Project)
        .where(Project.user_id == user_id)
        .order_by(Project.created_at.desc())
    )
    return list(result.scalars().all())


async def delete_project(db: AsyncSession, project: Project) -> None:
    await db.delete(project)
    await db.flush()


async def bulk_upsert(db: AsyncSession, rows: list[FileMetrics]) -> None:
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

    statement = pg_insert(FileMetrics).values(values)
    statement = statement.on_conflict_do_update(
        constraint="uq_file_metrics_project_file_commit",
        set_={
            "metrics_json": statement.excluded.metrics_json,
            "function_metrics": statement.excluded.function_metrics,
            "status": statement.excluded.status,
            "error_message": statement.excluded.error_message,
        },
    )
    await db.execute(statement)


async def get_metrics_by_project(
    db: AsyncSession,
    project_id: uuid.UUID,
) -> list[FileMetrics]:
    result = await db.execute(
        select(FileMetrics)
        .where(FileMetrics.project_id == project_id)
        .order_by(FileMetrics.file_path)
    )
    return list(result.scalars().all())


async def get_status_counts(
    db: AsyncSession,
    project_id: uuid.UUID,
) -> dict[str, int]:
    result = await db.execute(
        select(FileMetrics.status, func.count().label("n"))
        .where(FileMetrics.project_id == project_id)
        .group_by(FileMetrics.status)
    )

    counts: dict[str, int] = {status.value: 0 for status in ExtractionStatus}
    total = 0
    for status_value, count in result.all():
        counts[status_value.value] = count
        total += count
    counts["total"] = total
    return counts


async def close_interrupted_extractions(db: AsyncSession) -> None:
    """Fail extractions left unfinished by a previous process. Call only at startup."""
    await db.execute(
        update(FileMetrics)
        .where(FileMetrics.status == ExtractionStatus.PENDING)
        .values(
            status=ExtractionStatus.FAILED,
            error_message=EXTRACTION_INTERRUPTED,
        )
    )
    # A new project has no rows until its first extraction finishes.
    projects = await db.execute(
        select(Project.id, Project.last_commit_sha).where(~Project.file_metrics.any())
    )
    for project_id, commit_sha in projects.all():
        db.add(
            FileMetrics(
                project_id=project_id,
                file_path="__extraction_error__",
                commit_sha=commit_sha,
                status=ExtractionStatus.FAILED,
                error_message=EXTRACTION_INTERRUPTED,
            )
        )
    await db.commit()


async def delete_by_project(db: AsyncSession, project_id: uuid.UUID) -> None:
    await db.execute(
        delete(FileMetrics).where(FileMetrics.project_id == project_id)
    )
