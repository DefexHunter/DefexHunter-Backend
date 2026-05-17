import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_token
from app.modules.auth.models import EmailVerification, RefreshToken, User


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
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user


async def update_user(db: AsyncSession, user: User) -> User:
    await db.flush()
    await db.refresh(user)
    return user


async def delete_all_for_user(db: AsyncSession, user_id: uuid.UUID) -> None:
    await db.execute(
        delete(RefreshToken).where(RefreshToken.user_id == user_id)
    )


async def create(
    db: AsyncSession,
    token: str,
    user_id: uuid.UUID,
    expires_at: datetime,
) -> RefreshToken:
    refresh_token = RefreshToken(
        token=hash_token(token),
        user_id=user_id,
        expires_at=expires_at,
    )
    db.add(refresh_token)
    return refresh_token


async def get_valid(db: AsyncSession, token: str) -> RefreshToken | None:
    result = await db.execute(
        select(RefreshToken).where(
            RefreshToken.token == hash_token(token),
            RefreshToken.revoked == False,  # noqa: E712
            RefreshToken.expires_at > datetime.now(timezone.utc),
        )
    )
    return result.scalar_one_or_none()


async def revoke(db: AsyncSession, token: str) -> bool:
    result = await db.execute(
        delete(RefreshToken).where(RefreshToken.token == hash_token(token))
    )
    await db.commit()
    return result.rowcount > 0


async def purge_expired(db: AsyncSession) -> None:
    await db.execute(
        delete(RefreshToken).where(
            RefreshToken.expires_at <= datetime.now(timezone.utc)
        )
    )
    await db.commit()


async def upsert(
    db: AsyncSession,
    email: str,
    otp_hash: str,
    password_hash: str,
    expires_at: datetime,
    first_name: str | None = None,
    last_name: str | None = None,
) -> EmailVerification:
    await db.execute(
        delete(EmailVerification).where(EmailVerification.email == email)
    )
    verification = EmailVerification(
        email=email,
        otp_hash=otp_hash,
        password_hash=password_hash,
        expires_at=expires_at,
        first_name=first_name,
        last_name=last_name,
    )
    db.add(verification)
    await db.flush()
    return verification


async def get_pending(
    db: AsyncSession,
    email: str,
    *,
    for_update: bool = False,
) -> EmailVerification | None:
    query = select(EmailVerification).where(
        EmailVerification.email == email,
        EmailVerification.expires_at > datetime.now(timezone.utc),
    )
    if for_update:
        query = query.with_for_update()

    result = await db.execute(query)
    return result.scalar_one_or_none()


async def delete_by_email(db: AsyncSession, email: str) -> None:
    await db.execute(
        delete(EmailVerification).where(EmailVerification.email == email)
    )
    await db.flush()


async def purge_expired_verifications(db: AsyncSession) -> None:
    await db.execute(
        delete(EmailVerification).where(
            EmailVerification.expires_at <= datetime.now(timezone.utc)
        )
    )
    await db.commit()
