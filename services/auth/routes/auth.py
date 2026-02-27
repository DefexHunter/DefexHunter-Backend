"""Authentication routes — email signup/login, GitHub OAuth, token refresh, logout.

All endpoints use Authorization: Bearer <access_token> — no cookies anywhere.
Tokens are returned in the JSON response body.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, get_current_user
from app.core.oauth_state import generate_state, validate_state
from services.auth.models.user import User
from services.auth.schemas.auth import (
    AccessTokenResponse,
    AuthMessage,
    LoginRequest,
    LogoutRequest,
    OTPSentResponse,
    OTPVerifyRequest,
    RefreshRequest,
    SignupRequest,
    TokenResponse,
)
from services.auth.schemas.user import UserRead
from services.auth.service import auth_service, github_service

router = APIRouter()

_CONNECT_EXTRA = "connect"  # marks the connect flow inside the state payload


# ──────────────────── Email Signup (two-step with OTP) ───────────


@router.post(
    "/signup/email",
    response_model=OTPSentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Step 1 — initiate email signup, sends OTP to the given address",
)
async def signup_email(
    data: SignupRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Validate credentials and send a 6-digit OTP to the email.

    The user account is **not** created yet — call ``/signup/email/verify``
    with the received OTP to complete registration and receive tokens.
    """
    return await auth_service.initiate_email_signup(db, data, background_tasks)


@router.post(
    "/signup/email/verify",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Step 2 — verify OTP and complete email signup, returns tokens",
)
async def verify_email_signup(
    data: OTPVerifyRequest,
    db: AsyncSession = Depends(get_db),
):
    """Submit the OTP received by email.

    On success the user account is created and access + refresh tokens
    are returned immediately — no separate login step needed.
    """
    tokens, _user = await auth_service.verify_email_otp(db, str(data.email), data.otp)
    return tokens


# ──────────────────── 3–5  GitHub OAuth ──────────────────────────


@router.get(
    "/github",
    summary="Redirect to GitHub OAuth",
)
async def github_login():
    """Generate a signed HMAC state and redirect to GitHub.

    The state is self-contained (nonce + timestamp + HMAC) — no session or
    cookie is needed to verify it on the callback.
    """
    state = generate_state()
    url = github_service.get_github_auth_url(state=state)
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get(
    "/github/callback",
    response_model=TokenResponse,
    summary="GitHub OAuth callback — returns access + refresh tokens",
)
async def github_callback(
    code: str,
    state: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Handle the callback from GitHub. Works for signup and login.

    GitHub passes back the ``state`` we generated.  We validate its HMAC
    signature and TTL right here — no cookie comparison needed.
    """
    validate_state(state, expected_extra="")
    tokens, _user = await auth_service.signup_or_login_github(db, code)
    return tokens


# ──────────────────── Connect GitHub (logged-in user) ────────────


@router.get(
    "/github/connect",
    summary="Connect GitHub to an existing email account",
)
async def github_connect(
    current_user: User = Depends(get_current_user),
):
    """Redirect a logged-in email user to GitHub to authorise account linking."""
    if current_user.github_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A GitHub account is already linked to your profile.",
        )
    state = generate_state(extra=_CONNECT_EXTRA)
    url = github_service.get_github_connect_url(state=state)
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get(
    "/github/connect/callback",
    response_model=UserRead,
    summary="GitHub connect callback — links GitHub to the current user",
)
async def github_connect_callback(
    code: str,
    state: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Called by GitHub after the user authorises the connect flow."""
    validate_state(state, expected_extra=_CONNECT_EXTRA)
    user = await auth_service.connect_github(db, current_user, code)
    return user


# ──────────────────── 6 & 7 & 10  Email Login ───────────────────


@router.post(
    "/login/email",
    response_model=TokenResponse,
    summary="Email login — returns access + refresh tokens",
)
async def login_email(
    data: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    tokens, _user = await auth_service.login_email(db, data)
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
    """Send ``{"refresh_token": "<token>"}`` — receive a new access token.

    The refresh token is validated against the DB (must not be revoked).
    """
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
    """Send ``{"refresh_token": "<token>"}`` to permanently revoke the session.

    The access token will expire on its own (short TTL).
    The refresh token is immediately marked revoked in the DB.
    """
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

