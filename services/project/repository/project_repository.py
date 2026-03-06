import uuid

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from services.project.models.project import Project


async def create(db: AsyncSession, project: Project) -> Project:
    """Stage a new project row.

    Flushes (assigns DB-generated values) but does NOT commit.
    The caller is responsible for committing.
    """
    db.add(project)
    await db.flush()
    await db.refresh(project)
    return project


async def get_by_id(
    db: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID,
) -> Project | None:
    """Fetch a project only if it belongs to the given user."""
    result = await db.execute(
        select(Project).where(
            Project.id == project_id,
            Project.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


async def list_by_user(db: AsyncSession, user_id: uuid.UUID) -> list[Project]:
    """Return all projects belonging to a user, newest first."""
    result = await db.execute(
        select(Project)
        .where(Project.user_id == user_id)
        .order_by(Project.created_at.desc())
    )
    return list(result.scalars().all())


async def delete_project(db: AsyncSession, project: Project) -> None:
    """Delete a project row. Caller must commit."""
    await db.delete(project)
    await db.flush()

