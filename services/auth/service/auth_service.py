"""Authentication / authorization service – orchestrates all auth flows."""

import re
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    encrypt_github_token,
    decode_token,
    JWTError,
    generate_otp,
    hash_otp,
)
from services.auth.models.user import User, UserRole
from services.auth.repository import user_repository
from services.auth.repository import refresh_token_repository
from services.auth.repository import email_verification_repository
from services.auth.schemas.auth import SignupRequest, LoginRequest, TokenResponse, OTPSentResponse
from services.auth.schemas.user import UserRead
from services.auth.service import github_service
from services.auth.service.email_service import send_otp_email

# ---------- helpers ----------

_STRONG_PASSWORD_RE = re.compile(
    r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[!@#$%^&*()_\-+=]).{8,}$"
)


def _validate_strong_password(password: str) -> None:
    if not _STRONG_PASSWORD_RE.match(password):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Password must be at least 8 characters and include "
                "uppercase, lowercase, digit, and special character."
            ),
        )


async def _issue_tokens(db: AsyncSession, user: User) -> TokenResponse:
    """Create access + refresh tokens, persist the refresh token in the DB.

    Commits ALL pending session changes (including any unflushed user mutations
    staged by the caller) together with the token insert in a single transaction.

      1. Delete every existing refresh token for this user.
      2. Insert the brand-new token.
      3. Single commit — user changes + both token steps succeed or all roll back.
    """
    access = create_access_token(subject=str(user.id), role=user.role.value)
    refresh, expires_at = create_refresh_token(subject=str(user.id))

    # Step 1 — wipe previous sessions (no commit yet)
    await refresh_token_repository.delete_all_for_user(db, user.id)

    # Step 2 — insert the new token (no commit yet)
    await refresh_token_repository.create(
        db, token=refresh, user_id=user.id, expires_at=expires_at
    )

    # Step 3 — commit both operations atomically
    await db.commit()

    return TokenResponse(access_token=access, refresh_token=refresh)


# ---------- SIGNUP ----------


async def initiate_email_signup(
    db: AsyncSession,
    data: SignupRequest,
    background_tasks: BackgroundTasks,
) -> OTPSentResponse:
    """Step 1 — validate credentials, store a pending OTP, send it by email.

    Does NOT create a user yet.  Returns a simple confirmation message.
    Email is dispatched in the background so the response is immediate.
    """
    _validate_strong_password(data.password)

    # Reject if the email is already a registered account
    existing = await user_repository.get_by_email(db, str(data.email))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered.",
        )

    otp = generate_otp()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.OTP_EXPIRE_MINUTES)

    # Persist hashed OTP + hashed password (overwrites any previous pending signup)
    await email_verification_repository.upsert(
        db,
        email=str(data.email),
        otp_hash=hash_otp(otp),
        password_hash=hash_password(data.password),
        expires_at=expires_at,
        first_name=data.first_name,
        last_name=data.last_name,
    )
    await db.commit()

    # Send email in the background — response returns immediately
    background_tasks.add_task(send_otp_email, str(data.email), otp)

    return OTPSentResponse(
        detail=f"A verification code has been sent to {data.email}. It expires in {settings.OTP_EXPIRE_MINUTES} minutes.",
        email=str(data.email),
    )


async def verify_email_otp(db: AsyncSession, email: str, otp: str) -> tuple[TokenResponse, UserRead]:
    """Step 2 — verify the OTP, create the user, issue tokens.

    Raises 400 if the OTP is wrong or expired, or if already used.
    Uses SELECT FOR UPDATE to prevent race conditions.
    """
    # Lock the row to prevent concurrent verification attempts
    pending = await email_verification_repository.get_pending(db, email, for_update=True)

    # Deliberately vague error to avoid user-enumeration
    if not pending:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code.",
        )

    if pending.otp_hash != hash_otp(otp):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code.",
        )

    # OTP is valid — delete the pending row and create the real user
    await email_verification_repository.delete_by_email(db, email)

    user = User(
        email=email,
        password_hash=pending.password_hash,
        first_name=pending.first_name,
        last_name=pending.last_name,
        role=UserRole.USER,
    )

    try:
        user = await user_repository.create_user(db, user)
    except Exception as e:
        # Handle unique constraint violation (concurrent verification or user already exists)
        if "unique" in str(e).lower() or "duplicate" in str(e).lower():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This verification code has already been used or the account already exists.",
            )
        raise

    tokens = await _issue_tokens(db, user)  # commits everything atomically
    return tokens, UserRead.model_validate(user)


async def signup_or_login_github(db: AsyncSession, code: str) -> tuple[TokenResponse, UserRead]:
    """Scenarios 3, 4, 5 & 8, 9: GitHub OAuth callback."""
    gh_access_token = await github_service.exchange_code_for_token(code)

    gh_user = await github_service.get_github_user(gh_access_token)
    github_id: int = gh_user["github_id"]
    email: str = gh_user["email"]

    # Scenario 8 – returning GitHub user
    user = await user_repository.get_by_github_id(db, github_id)
    if user:
        user.github_token_encrypted = encrypt_github_token(gh_access_token)
        user = await user_repository.update_user(db, user)
        return await _issue_tokens(db, user), UserRead.model_validate(user)

    # Scenario 4 / 9 – email exists, link accounts
    user = await user_repository.get_by_email(db, email)
    if user:
        user.github_id = github_id
        user.github_token_encrypted = encrypt_github_token(gh_access_token)
        user = await user_repository.update_user(db, user)
        return await _issue_tokens(db, user), UserRead.model_validate(user)

    # Scenario 3 – brand-new GitHub user
    user = User(
        email=email,
        github_id=github_id,
        github_token_encrypted=encrypt_github_token(gh_access_token),
        role=UserRole.USER,
    )
    user = await user_repository.create_user(db, user)
    return await _issue_tokens(db, user), UserRead.model_validate(user)


# ---------- CONNECT GITHUB (logged-in email user) ----------


async def connect_github(db: AsyncSession, current_user: User, code: str) -> UserRead:
    """Authenticated email user connects their GitHub account."""
    if current_user.github_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GitHub account is already linked to your profile.",
        )

    gh_access_token = await github_service.exchange_code_for_token(
        code, redirect_uri=settings.GITHUB_CONNECT_REDIRECT_URI
    )
    gh_user = await github_service.get_github_user(gh_access_token)
    github_id: int = gh_user["github_id"]

    existing = await user_repository.get_by_github_id(db, github_id)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This GitHub account is already linked to another user.",
        )

    current_user.github_id = github_id
    current_user.github_token_encrypted = encrypt_github_token(gh_access_token)
    updated_user = await user_repository.update_user(db, current_user)
    await db.commit()  # persist the GitHub link atomically
    await db.refresh(updated_user)
    return UserRead.model_validate(updated_user)


# ---------- LOGIN ----------


async def login_email(db: AsyncSession, data: LoginRequest) -> tuple[TokenResponse, UserRead]:
    """Scenarios 6, 7, 10: Email login."""
    user = await user_repository.get_by_email(db, str(data.email))

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    if user.password_hash is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account uses GitHub authentication.",
        )

    if not verify_password(data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    tokens = await _issue_tokens(db, user)
    return tokens, UserRead.model_validate(user)


# ---------- TOKEN ----------


async def refresh_access_token(db: AsyncSession, refresh_token: str) -> str:
    """Issue new access token from a valid, DB-persisted refresh token."""

    # 1. Validate JWT signature & expiry
    try:
        payload = decode_token(refresh_token)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token is invalid or expired.",
        )

    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token type invalid.",
        )

    # 2. Check the token actually exists in the DB and has not been revoked
    rt_row = await refresh_token_repository.get_valid(db, refresh_token)
    if not rt_row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked or does not exist.",
        )

    sub: str = payload.get("sub", "")
    user = await user_repository.get_by_id(db, uuid.UUID(sub))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )
    return create_access_token(subject=str(user.id), role=user.role.value)


# ---------- LOGOUT ----------


async def logout(db: AsyncSession, refresh_token: str) -> None:
    """Revoke the refresh token so it can never be reused.

    Raises 401 if the token doesn't exist or was already revoked.
    """
    revoked = await refresh_token_repository.revoke(db, refresh_token)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or already revoked refresh token.",
        )


