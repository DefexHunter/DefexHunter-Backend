"""CRUD helpers for pending email verifications."""

from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.auth.models.email_verification import EmailVerification


async def upsert(
    db: AsyncSession,
    email: str,
    otp_hash: str,
    password_hash: str,
    expires_at: datetime,
    first_name: str | None = None,
    last_name: str | None = None,
) -> EmailVerification:
    """Insert or replace the pending verification for this email.

    Calling this a second time (e.g. user requests a new OTP) simply
    overwrites the old row so stale codes are immediately invalidated.
    """
    await db.execute(
        delete(EmailVerification).where(EmailVerification.email == email)
    )
    ev = EmailVerification(
        email=email,
        otp_hash=otp_hash,
        password_hash=password_hash,
        expires_at=expires_at,
        first_name=first_name,
        last_name=last_name,
    )
    db.add(ev)
    await db.flush()
    return ev


async def get_pending(db: AsyncSession, email: str, *, for_update: bool = False) -> EmailVerification | None:
    """Return the pending verification row only if it has not expired.

    Args:
        db: Database session
        email: Email address to look up
        for_update: If True, locks the row with SELECT FOR UPDATE to prevent race conditions
    """
    query = select(EmailVerification).where(
        EmailVerification.email == email,
        EmailVerification.expires_at > datetime.now(timezone.utc),
    )

    if for_update:
        query = query.with_for_update()

    result = await db.execute(query)
    return result.scalar_one_or_none()


async def delete_by_email(db: AsyncSession, email: str) -> None:
    """Hard-delete the verification row after a successful OTP check.

    Flushes the deletion to ensure it's processed before subsequent operations.
    Caller is responsible for committing the transaction.
    """
    await db.execute(
        delete(EmailVerification).where(EmailVerification.email == email)
    )
    await db.flush()


async def purge_expired(db: AsyncSession) -> None:
    """Remove rows that have already expired — call from a scheduled task."""
    await db.execute(
        delete(EmailVerification).where(
            EmailVerification.expires_at <= datetime.now(timezone.utc)
        )
    )
    await db.commit()

