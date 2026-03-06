import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.auth.models.user import User


async def get_by_id(db: AsyncSession, user_id: uuid.UUID) -> User | None:
    result = await db.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def get_by_username(db: AsyncSession, username: str) -> User | None:
    result = await db.execute(select(User).where(User.username == username))
    return result.scalar_one_or_none()


async def get_by_github_id(db: AsyncSession, github_id: int) -> User | None:
    result = await db.execute(select(User).where(User.github_id == github_id))
    return result.scalar_one_or_none()


async def create_user(db: AsyncSession, user: User) -> User:
    """Stage a new user row.

    Flushes (assigns DB-generated values like id) but does NOT commit.
    The caller is responsible for committing as part of a wider unit of work.
    """
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user


async def update_user(db: AsyncSession, user: User) -> User:
    """Flush pending changes to the session without committing.

    The caller is responsible for calling ``db.commit()`` so that user
    updates and any related token operations land in a single transaction.
    """
    await db.flush()
    await db.refresh(user)
    return user



