"""Authentication routes — username/password signup/login, GitHub OAuth, token refresh, logout.

All endpoints use Authorization: Bearer <access_token> — no cookies anywhere.
Tokens are returned in the JSON response body, except GitHub OAuth callbacks which
redirect to the frontend with tokens as query parameters.
"""

import urllib.parse
import uuid

from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from fastapi.responses import RedirectResponse, FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_db, get_current_user
from app.core.oauth_state import generate_state, validate_state
from app.core.security import decode_token, JWTError
from services.auth.models.user import User
from services.auth.repository import user_repository
from services.auth.schemas.auth import (
    AccessTokenResponse,
    AuthMessage,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    SignupRequest,
    TokenResponse,
)
from services.auth.schemas.user import UserRead, UserUpdate, PasswordUpdate
from services.auth.service import auth_service, github_service

router = APIRouter()


# ──────────────────── Username / Password Signup ─────────────────


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register with username + password — returns tokens immediately",
)
async def signup(
    data: SignupRequest,
    db: AsyncSession = Depends(get_db),
):
    """Create a new account with a username and password.

    Returns access + refresh tokens immediately — no email verification step.
    The user can optionally connect a GitHub account afterwards via ``/github/connect``.
    """
    tokens, _user = await auth_service.signup(db, data)
    return tokens


# ──────────────────── GitHub OAuth (signup / login) ──────────────


@router.get(
    "/github",
    summary="Redirect to GitHub OAuth (signup or login)",
)
async def github_login():
    """Generate a signed HMAC state and redirect to GitHub.

    Handles both new users (signup) and returning users (login) transparently.
    """
    state = generate_state()
    url = github_service.get_github_auth_url(state=state)
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get(
    "/github/callback",
    summary="GitHub OAuth callback — redirects to frontend with tokens",
    include_in_schema=False,  # not a JSON endpoint — browser redirect only
)
async def github_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Handle the callback from GitHub.

    On success  → 302 redirect to ``{FRONTEND_URL}/auth/callback?access_token=…&refresh_token=…``
    On failure  → 302 redirect to ``{FRONTEND_URL}/login?error=…``
    """
    def _error_redirect(msg: str) -> RedirectResponse:
        url = f"{settings.FRONTEND_URL}/login?error={urllib.parse.quote(msg)}"
        return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)

    # GitHub can send an error param (e.g. user denied access)
    if error:
        return _error_redirect(error)

    # Explicit guard — missing code or state means the callback is malformed
    if not code or not state:
        return _error_redirect("Missing code or state parameter from GitHub.")

    try:
        extra = validate_state(state, expected_extra_prefix="")
        # Reject states that were meant for the connect flow
        if extra.startswith("connect:"):
            return _error_redirect("Invalid state for this flow.")
        tokens, _user = await auth_service.signup_or_login_github(db, code)
    except Exception as exc:
        return _error_redirect(str(exc))

    redirect_url = (
        f"{settings.FRONTEND_URL}/auth/callback"
        f"?access_token={urllib.parse.quote(tokens.access_token)}"
        f"&refresh_token={urllib.parse.quote(tokens.refresh_token)}"
    )
    return RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)


# ──────────────────── Connect GitHub (logged-in user) ────────────


@router.get(
    "/github/connect",
    summary="Connect GitHub to an existing username/password account",
)
async def github_connect(
    access_token: str,
    db: AsyncSession = Depends(get_db),
):
    # Validate the access token
    try:
        payload = decode_token(access_token)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
        )

    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
        )

    user_id_str = payload.get("sub", "")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload.",
        )

    current_user = await user_repository.get_by_id(db, uuid.UUID(user_id_str))
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )

    if current_user.github_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GitHub account is already linked to your profile.",
        )
    state = generate_state(extra=f"connect:{access_token}")
    url = github_service.get_github_connect_url(state=state)
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get(
    "/github/connect/callback",
    summary="GitHub connect callback — links GitHub to the current user",
    include_in_schema=False,  # browser redirect only
)
async def github_connect_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Called by GitHub after the user authorises the connect flow.

    The access token is extracted from the signed state (embedded by
    ``/github/connect``) — no Authorization header required here since
    GitHub drives this request as a browser redirect.

    On success  → 302 redirect to ``{FRONTEND_URL}/settings/github?connected=true``
    On failure  → 302 redirect to ``{FRONTEND_URL}/settings/github?error=…``
    """
    def _error_redirect(msg: str) -> RedirectResponse:
        url = f"{settings.FRONTEND_URL}/auth/callback?error={urllib.parse.quote(msg)}"
        return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)

    if error:
        return _error_redirect(error)

    if not code or not state:
        return _error_redirect("Missing code or state parameter from GitHub.")

    try:
        # Validate state and extract "connect:<access_token>"
        extra = validate_state(state, expected_extra_prefix="connect:")
        access_token = extra[len("connect:"):]

        # Decode the access token to get the user id
        try:
            payload = decode_token(access_token)
        except JWTError:
            return _error_redirect("Your session has expired. Please log in again and retry.")

        if payload.get("type") != "access":
            return _error_redirect("Invalid token type in state.")

        user_id_str = payload.get("sub", "")
        if not user_id_str:
            return _error_redirect("Invalid token payload.")

        current_user = await user_repository.get_by_id(db, uuid.UUID(user_id_str))
        if not current_user:
            return _error_redirect("User not found.")

        await auth_service.connect_github(db, current_user, code)

    except HTTPException as exc:
        return _error_redirect(exc.detail)
    except Exception as exc:
        return _error_redirect(str(exc))

    redirect_url = f"{settings.FRONTEND_URL}/auth/callback?connected=true"
    return RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)


# ──────────────────── Login ──────────────────────────────────────


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Login with username + password — returns tokens",
)
async def login(
    data: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    tokens, _user = await auth_service.login(db, data)
    return tokens


# ──────────────────── Token Refresh ──────────────────────────────


@router.post(
    "/refresh",
    response_model=AccessTokenResponse,
    summary="Refresh access token",
)
async def refresh_token(
    body: RefreshRequest,
    db: AsyncSession = Depends(get_db),
):
    """Send ``{"refresh_token": "<token>"}`` — receive a new access token."""
    new_access = await auth_service.refresh_access_token(db, body.refresh_token)
    return AccessTokenResponse(access_token=new_access)


# ──────────────────── Logout ─────────────────────────────────────


@router.post(
    "/logout",
    response_model=AuthMessage,
    summary="Logout — revokes the refresh token",
)
async def logout(
    body: LogoutRequest,
    db: AsyncSession = Depends(get_db),
):
    """Send ``{"refresh_token": "<token>"}`` to permanently revoke the session."""
    await auth_service.logout(db, body.refresh_token)
    return AuthMessage(detail="Successfully logged out.")


# ──────────────────── Get Current User ───────────────────────────


@router.get(
    "/me",
    response_model=UserRead,
    summary="Get current authenticated user",
)
async def me(current_user: User = Depends(get_current_user)):
    return current_user


# ──────────────────── Update Current User Profile ────────────────

@router.patch(
    "/me",
    response_model=UserRead,
    summary="Update current authenticated user's profile",
)
async def update_me(
    update_data: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await auth_service.update_profile(db, current_user, update_data)


# ──────────────────── Update Current User Password ───────────────

@router.put(
    "/me/password",
    response_model=AuthMessage,
    summary="Update current authenticated user's password",
)
async def update_my_password(
    passwords: PasswordUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await auth_service.update_password(db, current_user, passwords)


# ──────────────────── Profile Picture Upload/Fetch ────────────────


@router.post(
    "/me/profile-picture",
    response_model=UserRead,
    summary="Upload a profile picture for the current user",
)
async def upload_profile_picture(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await auth_service.upload_profile_picture(db, current_user, file)


@router.get(
    "/me/profile-picture",
    summary="Get current user's profile picture",
    responses={200: {"content": {"image/*": {}}}},
)
async def get_my_profile_picture(
    current_user: User = Depends(get_current_user),
):
    path, mime = auth_service.resolve_profile_picture_path(current_user)
    return FileResponse(path, media_type=mime)


@router.get(
    "/users/{user_id}/profile-picture",
    summary="Get a user's profile picture by user id",
    responses={200: {"content": {"image/*": {}}}},
)
async def get_user_profile_picture(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    user = await user_repository.get_by_id(db, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    path, mime = auth_service.resolve_profile_picture_path(user)
    return FileResponse(path, media_type=mime)



