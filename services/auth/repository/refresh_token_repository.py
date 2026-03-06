import uuid
from datetime import datetime, timezone

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_token
from services.auth.models.refresh_token import RefreshToken


async def delete_all_for_user(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Hard-delete every refresh token for a user."""
    await db.execute(
        delete(RefreshToken).where(RefreshToken.user_id == user_id)
    )
    # No commit here — caller commits as part of a wider unit of work.


async def create(db: AsyncSession, token: str, user_id: uuid.UUID, expires_at: datetime) -> RefreshToken:
    """Persist a new refresh token row.

    Stores a SHA-256 hash of the token, never the raw JWT.
    Always call ``delete_all_for_user`` in the same transaction before this.
    """
    rt = RefreshToken(
        token=hash_token(token),
        user_id=user_id,
        expires_at=expires_at,
    )
    db.add(rt)
    # No commit here — caller commits once after both delete + insert.
    return rt


async def get_valid(db: AsyncSession, token: str) -> RefreshToken | None:
    """Return the token row only if it exists, is not revoked, and has not expired."""
    result = await db.execute(
        select(RefreshToken).where(
            RefreshToken.token == hash_token(token),
            RefreshToken.revoked == False,  # noqa: E712
            RefreshToken.expires_at > datetime.now(timezone.utc),
        )
    )
    return result.scalar_one_or_none()


async def revoke(db: AsyncSession, token: str) -> bool:
    """Hard-delete a single token row (logout).

    Returns True if a token row was deleted, False if no matching token existed.
    """
    result = await db.execute(
        delete(RefreshToken).where(RefreshToken.token == hash_token(token))
    )
    await db.commit()
    return result.rowcount > 0


async def purge_expired(db: AsyncSession) -> None:
    """Delete rows that have already expired — call from a scheduled task."""
    await db.execute(
        delete(RefreshToken).where(
            RefreshToken.expires_at <= datetime.now(timezone.utc)
        )
    )
    await db.commit()

