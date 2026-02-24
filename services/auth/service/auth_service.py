"""Authentication / authorization service – orchestrates all auth flows."""

import re
import uuid

from fastapi import HTTPException, status
from jose import JWTError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    encrypt_github_token,
    decode_token,
)
from services.auth.models.user import User, UserRole
from services.auth.repository import user_repository
from services.auth.schemas.auth import SignupRequest, LoginRequest, TokenResponse
from services.auth.schemas.user import UserRead
from services.auth.service import github_service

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


def _issue_tokens(user: User) -> TokenResponse:
    access = create_access_token(subject=str(user.id), role=user.role.value)
    refresh = create_refresh_token(subject=str(user.id))
    return TokenResponse(access_token=access, refresh_token=refresh)


# ---------- SIGNUP ----------


async def signup_email(db: AsyncSession, data: SignupRequest) -> tuple[TokenResponse, UserRead]:
    """Scenario 1 & 2: Email signup."""
    _validate_strong_password(data.password)

    existing = await user_repository.get_by_email(db, str(data.email))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered.",
        )

    user = User(
        email=str(data.email),
        password_hash=hash_password(data.password),
        role=UserRole.USER,
    )
    user = await user_repository.create_user(db, user)
    tokens = _issue_tokens(user)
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
        return _issue_tokens(user), UserRead.model_validate(user)

    # Scenario 4 / 9 – email exists, link accounts
    user = await user_repository.get_by_email(db, email)
    if user:
        user.github_id = github_id
        user.github_token_encrypted = encrypt_github_token(gh_access_token)
        user = await user_repository.update_user(db, user)
        return _issue_tokens(user), UserRead.model_validate(user)

    # Scenario 3 – brand-new GitHub user
    user = User(
        email=email,
        github_id=github_id,
        github_token_encrypted=encrypt_github_token(gh_access_token),
        role=UserRole.USER,
    )
    user = await user_repository.create_user(db, user)
    return _issue_tokens(user), UserRead.model_validate(user)


# ---------- CONNECT GITHUB (logged-in email user) ----------


async def connect_github(db: AsyncSession, current_user: User, code: str) -> UserRead:
    """Authenticated email user connects their GitHub account."""
    if current_user.github_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GitHub account is already linked to your profile.",
        )

    gh_access_token = await github_service.exchange_code_for_token(code)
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

    tokens = _issue_tokens(user)
    return tokens, UserRead.model_validate(user)


# ---------- TOKEN ----------


async def refresh_access_token(db: AsyncSession, refresh_token: str) -> str:
    """Issue new access token from a valid refresh token."""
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

    sub: str = payload.get("sub", "")
    user = await user_repository.get_by_id(db, uuid.UUID(sub))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )
    return create_access_token(subject=str(user.id), role=user.role.value)

