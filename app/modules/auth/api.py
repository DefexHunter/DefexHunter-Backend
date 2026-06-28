"""Authentication API routes."""

import urllib.parse
import uuid
import logging
from urllib.parse import urlparse

from fastapi import APIRouter, Cookie, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_db
from app.core.oauth_state import validate_state
from app.modules.auth.dependencies import get_current_user
from app.modules.auth import service as auth_service
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    AccessTokenResponse,
    AuthMessage,
    GitHubAuthUrlResponse,
    LoginRequest,
    LogoutRequest,
    PasswordUpdate,
    RefreshRequest,
    SignupRequest,
    TokenExchangeRequest,
    TokenResponse,
    UserRead,
    UserUpdate,
)

router = APIRouter()
logger = logging.getLogger(__name__)

OAUTH_COOKIE_PATH = f"{settings.API_V1_STR}/auth"


def _frontend_backend_cross_site() -> bool:
    frontend = urlparse(settings.FRONTEND_URL)
    backend = urlparse(settings.GITHUB_REDIRECT_URI)
    if not frontend.hostname or not backend.hostname:
        return False
    return frontend.scheme != backend.scheme or frontend.hostname != backend.hostname


def _oauth_cookie_options(max_age: int) -> dict:
    cross_site = _frontend_backend_cross_site()
    secure = settings.FRONTEND_URL.startswith("https") or settings.GITHUB_REDIRECT_URI.startswith("https")
    return {
        "httponly": True,
        "secure": secure,
        "samesite": "none" if cross_site else "lax",
        "max_age": max_age,
        "path": OAUTH_COOKIE_PATH,
    }


def _delete_oauth_cookie(response: Response, key: str) -> None:
    response.delete_cookie(key, path=OAUTH_COOKIE_PATH)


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
    tokens, _user = await auth_service.signup(db, data)
    return tokens


@router.get(
    "/github",
    summary="Redirect to GitHub OAuth",
)
async def github_login(response: Response):
    code_verifier = auth_service.create_pkce_verifier()
    url, state = auth_service.get_github_auth_url_and_state(code_verifier)
    redirect_resp = RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)
    redirect_resp.set_cookie(
        key="oauth_state",
        value=state,
        **_oauth_cookie_options(max_age=600),
    )
    redirect_resp.set_cookie(
        key="oauth_pkce_verifier",
        value=code_verifier,
        **_oauth_cookie_options(max_age=600),
    )
    return redirect_resp


@router.get(
    "/github/callback",
    summary="GitHub OAuth callback",
    include_in_schema=False,
)
async def github_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    oauth_state: str | None = Cookie(None),
    oauth_pkce_verifier: str | None = Cookie(None),
    db: AsyncSession = Depends(get_db),
):
    def _error_redirect(message: str, *, connect: bool = False) -> RedirectResponse:
        path = "/auth/callback" if connect else "/login"
        url = f"{settings.FRONTEND_URL}{path}?error={urllib.parse.quote(message)}"
        resp = RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)
        _delete_oauth_cookie(resp, "oauth_state")
        _delete_oauth_cookie(resp, "oauth_pkce_verifier")
        return resp

    if error:
        return _error_redirect(error)
    if not code or not state:
        return _error_redirect("Missing code or state parameter from GitHub.")
    if not oauth_pkce_verifier:
        return _error_redirect("Missing OAuth PKCE verifier. Please restart the login flow.")

    if not oauth_state or state != oauth_state:
        return _error_redirect(
            "OAuth state mismatch. Possible CSRF attack.",
            connect=state.startswith("connect:") if state else False
        )

    connect_flow = False
    try:
        extra = validate_state(state, expected_extra_prefix="")
        await auth_service.consume_oauth_state(db, state)
        if extra.startswith("connect:"):
            connect_flow = True
            user_id_str = extra[len("connect:"):]
            if not user_id_str:
                return _error_redirect("Invalid connect state payload.", connect=True)

            await auth_service.connect_github_by_user_id(
                db,
                uuid.UUID(user_id_str),
                code,
                oauth_pkce_verifier,
            )
            redirect_url = f"{settings.FRONTEND_URL}/auth/callback?connected=true"
            resp = RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)
            _delete_oauth_cookie(resp, "oauth_state")
            _delete_oauth_cookie(resp, "oauth_pkce_verifier")
            return resp

        tokens, _user = await auth_service.signup_or_login_github(
            db,
            code,
            oauth_pkce_verifier,
        )
    except HTTPException as exc:
        return _error_redirect(exc.detail, connect=connect_flow)
    except Exception:
        logger.exception("Unexpected GitHub OAuth callback failure")
        return _error_redirect(
            "GitHub sign-in failed unexpectedly. Please try again.",
            connect=connect_flow,
        )

    result_nonce = auth_service.create_result_nonce()
    temp_code = await auth_service.create_exchange_code(
        db, tokens.access_token, tokens.refresh_token, result_nonce
    )
    redirect_url = f"{settings.FRONTEND_URL}/auth/callback?code={temp_code}"
    resp = RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)
    _delete_oauth_cookie(resp, "oauth_state")
    _delete_oauth_cookie(resp, "oauth_pkce_verifier")
    resp.set_cookie(
        key="oauth_result_nonce",
        value=result_nonce,
        **_oauth_cookie_options(max_age=60),
    )
    return resp



@router.post(
    "/oauth/result",
    response_model=TokenResponse,
    summary="Exchange a one-time OAuth result code for app tokens",
)
async def oauth_result(
    body: TokenExchangeRequest,
    response: Response,
    oauth_result_nonce: str | None = Cookie(None),
    db: AsyncSession = Depends(get_db),
):
    tokens = await auth_service.exchange_temp_code(db, body.code, oauth_result_nonce)
    _delete_oauth_cookie(response, "oauth_result_nonce")
    return tokens


@router.post(
    "/github/exchange-code",
    response_model=TokenResponse,
    summary="Deprecated alias for exchanging a one-time OAuth result code",
    deprecated=True,
)
async def github_exchange_code(
    body: TokenExchangeRequest,
    response: Response,
    oauth_result_nonce: str | None = Cookie(None),
    db: AsyncSession = Depends(get_db),
):
    tokens = await auth_service.exchange_temp_code(db, body.code, oauth_result_nonce)
    _delete_oauth_cookie(response, "oauth_result_nonce")
    return tokens



@router.post(
    "/github/connect/authorize",
    response_model=GitHubAuthUrlResponse,
    summary="Create a GitHub connect authorization URL",
)
async def github_connect_authorize(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    code_verifier = auth_service.create_pkce_verifier()
    url, state = await auth_service.get_github_connect_url_and_state_for_user(
        db,
        current_user.id,
        code_verifier,
    )
    response.set_cookie(
        key="oauth_state",
        value=state,
        **_oauth_cookie_options(max_age=600),
    )
    response.set_cookie(
        key="oauth_pkce_verifier",
        value=code_verifier,
        **_oauth_cookie_options(max_age=600),
    )
    return GitHubAuthUrlResponse(authorization_url=url)


@router.delete(
    "/github/disconnect",
    response_model=UserRead,
    summary="Disconnect GitHub from the current user",
)
async def github_disconnect(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await auth_service.disconnect_github(db, current_user)



@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Login with username and password",
)
async def login(
    data: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    tokens, _user = await auth_service.login(db, data)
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
    new_access = await auth_service.refresh_access_token(db, body.refresh_token)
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
    await auth_service.logout(db, body.refresh_token)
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
    return await auth_service.update_profile(db, current_user, update_data)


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
    return await auth_service.update_password(db, current_user, passwords)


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
    summary="Get the current user's profile picture",
)
async def get_my_profile_picture(
    current_user: User = Depends(get_current_user),
):
    path, mime_type = auth_service.resolve_profile_picture_path(current_user)
    return FileResponse(path, media_type=mime_type)


@router.get(
    "/users/{user_id}/profile-picture",
    summary="Get user profile picture by ID",
)
async def get_user_profile_picture(
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    path, mime_type = await auth_service.get_profile_picture_path_by_user_id(db, user_id)
    return FileResponse(path, media_type=mime_type)
