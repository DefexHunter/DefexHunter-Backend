"""Authentication / authorization service – orchestrates all auth flows."""

import re
import uuid

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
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
)
from services.auth.models.user import User, UserRole
from services.auth.repository import user_repository
from services.auth.repository import refresh_token_repository
from services.auth.schemas.auth import SignupRequest, LoginRequest, TokenResponse
from services.auth.schemas.user import UserRead
from services.auth.service import github_service

# ---------- helpers ----------

_STRONG_PASSWORD_RE = re.compile(
    r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[!@#$%^&*()_\-+=]).{8,}$"
)

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_\-]{3,64}$")


def _validate_strong_password(password: str) -> None:
    if not _STRONG_PASSWORD_RE.match(password):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Password must be at least 8 characters and include "
                "uppercase, lowercase, digit, and special character."
            ),
        )


def _validate_username(username: str) -> None:
    if not _USERNAME_RE.match(username):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Username must be 3–64 characters and may only contain "
                "letters, digits, underscores, and hyphens."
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


async def signup(db: AsyncSession, data: SignupRequest) -> tuple[TokenResponse, UserRead]:
    """Register a new user with username + password.

    Validates the username format and password strength, then creates the user
    and issues tokens immediately — no email OTP step needed.
    """
    _validate_username(data.username)
    _validate_strong_password(data.password)

    existing = await user_repository.get_by_username(db, data.username)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already taken.",
        )

    user = User(
        username=data.username,
        password_hash=hash_password(data.password),
        role=UserRole.USER,
    )
    try:
        user = await user_repository.create_user(db, user)
        tokens = await _issue_tokens(db, user)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already taken.",
        )
    return tokens, UserRead.model_validate(user)


# ---------- GITHUB OAuth ----------


async def signup_or_login_github(db: AsyncSession, code: str) -> tuple[TokenResponse, UserRead]:
    """GitHub OAuth — sign up or log in via GitHub.

    Scenarios:
      - Returning GitHub user  → update stored token, issue new tokens.
      - New GitHub user        → create account using GitHub login as username
                                 (append suffix if taken), issue tokens.

    No email is touched — zero email/username conflicts possible.
    """
    gh_access_token = await github_service.exchange_code_for_token(code)
    gh_user = await github_service.get_github_user(gh_access_token)
    github_id: int = gh_user["github_id"]
    gh_login: str = gh_user["login"]

    # Returning GitHub user
    user = await user_repository.get_by_github_id(db, github_id)
    if user:
        user.github_token_encrypted = encrypt_github_token(gh_access_token)
        user = await user_repository.update_user(db, user)
        return await _issue_tokens(db, user), UserRead.model_validate(user)

    # New GitHub user — pick a unique username derived from GitHub login
    username = await _unique_github_username(db, gh_login)

    user = User(
        username=username,
        github_id=github_id,
        github_token_encrypted=encrypt_github_token(gh_access_token),
        role=UserRole.USER,
    )
    user = await user_repository.create_user(db, user)
    return await _issue_tokens(db, user), UserRead.model_validate(user)


async def _unique_github_username(db: AsyncSession, base: str) -> str:
    """Return ``base`` if available, otherwise ``base_2``, ``base_3``, …

    Invariants enforced:
      - Only [a-zA-Z0-9_-] characters (others replaced with ``_``).
      - Length ≥ 3 (padded with underscores if needed).
      - Length ≤ 64 (suffix trimming ensures this even for large counters).
    """
    sanitised = re.sub(r"[^a-zA-Z0-9_\-]", "_", base)[:64] or "user"
    # Enforce minimum 3-char length (same rule as password signup)
    if len(sanitised) < 3:
        sanitised = (sanitised + "___")[:3]
    candidate = sanitised
    counter = 2
    while await user_repository.get_by_username(db, candidate):
        suffix = f"_{counter}"
        max_base_len = 64 - len(suffix)
        candidate = f"{sanitised[:max_base_len]}{suffix}"
        counter += 1
    return candidate


# ---------- CONNECT GITHUB (logged-in username/password user) ----------


async def connect_github(db: AsyncSession, current_user: User, code: str) -> UserRead:
    """Authenticated username/password user links their GitHub account.

    After linking the user can use GitHub OAuth to log in and will be
    able to access GitHub-gated features (repo list, cloning, etc.).
    """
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
    await db.commit()
    await db.refresh(updated_user)
    return UserRead.model_validate(updated_user)


# ---------- LOGIN ----------


async def login(db: AsyncSession, data: LoginRequest) -> tuple[TokenResponse, UserRead]:
    """Username + password login."""
    user = await user_repository.get_by_username(db, data.username)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    if user.password_hash is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account uses GitHub authentication. Use the GitHub login button.",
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
    """Revoke the refresh token so it can never be reused."""
    revoked = await refresh_token_repository.revoke(db, refresh_token)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or already revoked refresh token.",
        )




