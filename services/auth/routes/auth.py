"""Authentication routes — email signup/login, GitHub OAuth, token refresh, logout."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_db, get_current_user
from services.auth.models.user import User
from services.auth.schemas.auth import AuthMessage, LoginRequest, SignupRequest, TokenResponse
from services.auth.schemas.user import UserRead
from services.auth.service import auth_service, github_service

router = APIRouter()

# ──────────────────────────── helpers ────────────────────────────


def _set_auth_cookies(response: Response, tokens: TokenResponse) -> None:
    """Set HttpOnly cookies for access and refresh tokens."""
    response.set_cookie(
        key="access_token",
        value=tokens.access_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=tokens.refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86_400,
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie("access_token")
    response.delete_cookie("refresh_token")


# ──────────────────── 1 & 2  Email Signup ────────────────────────


@router.post(
    "/signup/email",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Email signup",
)
async def signup_email(
    data: SignupRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    tokens, user = await auth_service.signup_email(db, data)
    _set_auth_cookies(response, tokens)
    return user


# ──────────────────── 3–5  GitHub OAuth ──────────────────────────


@router.get(
    "/github",
    summary="Redirect to GitHub OAuth",
)
async def github_login():
    """Redirect the user-agent to GitHub's authorization page."""
    url = github_service.get_github_auth_url()
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get(
    "/github/callback",
    response_model=UserRead,
    summary="GitHub OAuth callback",
)
async def github_callback(
    code: str,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Handle the callback from GitHub. Works for signup and login."""
    tokens, user = await auth_service.signup_or_login_github(db, code)
    _set_auth_cookies(response, tokens)
    return user


# ──────────────────── Connect GitHub (logged-in user) ────────────


@router.get(
    "/github/connect",
    summary="Connect GitHub to an existing email account",
)
async def github_connect(current_user: User = Depends(get_current_user)):
    """Redirect a logged-in email user to GitHub to authorise account linking."""
    if current_user.github_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GitHub account is already linked to your profile.",
        )
    url = github_service.get_github_connect_url()
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get(
    "/github/connect/callback",
    response_model=UserRead,
    summary="GitHub connect callback — links GitHub to the current user",
)
async def github_connect_callback(
    code: str,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Called by GitHub after the user authorises the connect flow."""
    user = await auth_service.connect_github(db, current_user, code)
    return user


# ──────────────────── 6 & 7 & 10  Email Login ───────────────────


@router.post(
    "/login/email",
    response_model=UserRead,
    summary="Email login",
)
async def login_email(
    data: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    tokens, user = await auth_service.login_email(db, data)
    _set_auth_cookies(response, tokens)
    return user


# ──────────────────── Token Refresh ──────────────────────────────


@router.post(
    "/refresh",
    response_model=AuthMessage,
    summary="Refresh access token",
)
async def refresh_token(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Read the refresh-token cookie and issue a new access token."""
    rt = request.cookies.get("refresh_token")
    if not rt:
        return Response(status_code=status.HTTP_401_UNAUTHORIZED)

    new_access = await auth_service.refresh_access_token(db, rt)
    response.set_cookie(
        key="access_token",
        value=new_access,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    return AuthMessage(detail="Access token refreshed.")


# ──────────────────── Logout ─────────────────────────────────────


@router.post(
    "/logout",
    response_model=AuthMessage,
    summary="Logout (clear cookies)",
)
async def logout(response: Response):
    _clear_auth_cookies(response)
    return AuthMessage(detail="Successfully logged out.")


# ──────────────────── Get Current User ───────────────────────────


@router.get(
    "/me",
    response_model=UserRead,
    summary="Get current authenticated user",
)
async def me(current_user: User = Depends(get_current_user)):
    return current_user

