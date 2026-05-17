"""Authentication API routes."""

import urllib.parse
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.dependencies import get_db
from app.core.oauth_state import generate_state, validate_state
from app.core.security import JWTError, decode_token
from app.modules.auth.dependencies import get_current_user
from app.modules.auth import github_service
from app.modules.auth import repository, service
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    AccessTokenResponse,
    AuthMessage,
    LoginRequest,
    LogoutRequest,
    PasswordUpdate,
    RefreshRequest,
    SignupRequest,
    TokenResponse,
    UserRead,
    UserUpdate,
)

router = APIRouter()


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register with username + password and receive tokens",
)
async def signup(
    data: SignupRequest,
    db: AsyncSession = Depends(get_db),
):
    tokens, _user = await service.signup(db, data)
    return tokens


@router.get(
    "/github",
    summary="Redirect to GitHub OAuth",
)
async def github_login():
    state = generate_state()
    url = github_service.get_github_auth_url(state=state)
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get(
    "/github/callback",
    summary="GitHub OAuth callback",
    include_in_schema=False,
)
async def github_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    def _error_redirect(message: str) -> RedirectResponse:
        url = f"{settings.FRONTEND_URL}/login?error={urllib.parse.quote(message)}"
        return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)

    if error:
        return _error_redirect(error)
    if not code or not state:
        return _error_redirect("Missing code or state parameter from GitHub.")

    try:
        extra = validate_state(state, expected_extra_prefix="")
        if extra.startswith("connect:"):
            return _error_redirect("Invalid state for this flow.")
        tokens, _user = await service.signup_or_login_github(db, code)
    except Exception as exc:
        return _error_redirect(str(exc))

    redirect_url = (
        f"{settings.FRONTEND_URL}/auth/callback"
        f"?access_token={urllib.parse.quote(tokens.access_token)}"
        f"&refresh_token={urllib.parse.quote(tokens.refresh_token)}"
    )
    return RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)


@router.get(
    "/github/connect",
    summary="Connect GitHub to an existing account",
)
async def github_connect(
    access_token: str,
    db: AsyncSession = Depends(get_db),
):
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

    current_user = await repository.get_by_id(db, uuid.UUID(user_id_str))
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

    state = generate_state(extra=f"connect:{current_user.id}")
    url = github_service.get_github_connect_url(state=state)
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get(
    "/github/connect/callback",
    summary="GitHub connect callback",
    include_in_schema=False,
)
async def github_connect_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    def _error_redirect(message: str) -> RedirectResponse:
        url = f"{settings.FRONTEND_URL}/auth/callback?error={urllib.parse.quote(message)}"
        return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)

    if error:
        return _error_redirect(error)
    if not code or not state:
        return _error_redirect("Missing code or state parameter from GitHub.")

    try:
        extra = validate_state(state, expected_extra_prefix="connect:")
        user_id_str = extra[len("connect:"):]
        if not user_id_str:
            return _error_redirect("Invalid connect state payload.")

        current_user = await repository.get_by_id(db, uuid.UUID(user_id_str))
        if not current_user:
            return _error_redirect("User not found.")

        await service.connect_github(db, current_user, code)
    except HTTPException as exc:
        return _error_redirect(exc.detail)
    except Exception as exc:
        return _error_redirect(str(exc))

    redirect_url = f"{settings.FRONTEND_URL}/auth/callback?connected=true"
    return RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Login with username and password",
)
async def login(
    data: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    tokens, _user = await service.login(db, data)
    return tokens


@router.post(
    "/refresh",
    response_model=AccessTokenResponse,
    summary="Refresh access token",
)
async def refresh_token(
    body: RefreshRequest,
    db: AsyncSession = Depends(get_db),
):
    new_access = await service.refresh_access_token(db, body.refresh_token)
    return AccessTokenResponse(access_token=new_access)


@router.post(
    "/logout",
    response_model=AuthMessage,
    summary="Logout and revoke the refresh token",
)
async def logout(
    body: LogoutRequest,
    db: AsyncSession = Depends(get_db),
):
    await service.logout(db, body.refresh_token)
    return AuthMessage(detail="Successfully logged out.")


@router.get(
    "/me",
    response_model=UserRead,
    summary="Get the current authenticated user",
)
async def me(current_user: User = Depends(get_current_user)):
    return current_user


@router.patch(
    "/me",
    response_model=UserRead,
    summary="Update the current user's profile",
)
async def update_me(
    update_data: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_profile(db, current_user, update_data)


@router.put(
    "/me/password",
    response_model=AuthMessage,
    summary="Update the current user's password",
)
async def update_my_password(
    passwords: PasswordUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_password(db, current_user, passwords)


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
    return await service.upload_profile_picture(db, current_user, file)


@router.get(
    "/me/profile-picture",
    summary="Get the current user's profile picture",
    responses={200: {"content": {"image/*": {}}}},
)
async def get_my_profile_picture(
    current_user: User = Depends(get_current_user),
):
    path, mime = service.resolve_profile_picture_path(current_user)
    return FileResponse(path, media_type=mime)


@router.get(
    "/users/{user_id}/profile-picture",
    summary="Get a user's profile picture by id",
    responses={200: {"content": {"image/*": {}}}},
)
async def get_user_profile_picture(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    user = await repository.get_by_id(db, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    path, mime = service.resolve_profile_picture_path(user)
    return FileResponse(path, media_type=mime)
