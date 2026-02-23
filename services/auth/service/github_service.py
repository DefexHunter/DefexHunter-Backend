from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, status

from app.core.config import settings

GITHUB_AUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_EMAILS_URL = "https://api.github.com/user/emails"


def get_github_auth_url(state: str | None = None) -> str:
    """Build the GitHub OAuth authorization URL.

    Args:
        state: Optional opaque value forwarded back by GitHub in the callback.
               Used to carry the logged-in user's ID for the connect flow.
    """
    params: dict = {
        "client_id": settings.GITHUB_CLIENT_ID,
        "redirect_uri": settings.GITHUB_REDIRECT_URI,
        "scope": "read:user user:email",
    }
    if state:
        params["state"] = state
    return f"{GITHUB_AUTH_URL}?{urlencode(params)}"


def get_github_connect_url() -> str:
    """Build the GitHub OAuth URL for the *connect* flow (logged-in user)."""
    params: dict = {
        "client_id": settings.GITHUB_CLIENT_ID,
        "redirect_uri": settings.GITHUB_CONNECT_REDIRECT_URI or settings.GITHUB_REDIRECT_URI,
        "scope": "read:user user:email",
    }
    return f"{GITHUB_AUTH_URL}?{urlencode(params)}"


async def exchange_code_for_token(code: str, redirect_uri: str | None = None) -> str:
    """Exchange an authorization code for a GitHub access token."""
    async with httpx.AsyncClient() as client:
        response = await client.post(
            GITHUB_TOKEN_URL,
            json={
                "client_id": settings.GITHUB_CLIENT_ID,
                "client_secret": settings.GITHUB_CLIENT_SECRET,
                "code": code,
                "redirect_uri": redirect_uri or settings.GITHUB_REDIRECT_URI,
            },
            headers={"Accept": "application/json"},
        )
        data = response.json()
        if "access_token" not in data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Failed to obtain GitHub access token.",
            )
        return data["access_token"]


async def get_github_user(access_token: str) -> dict:
    """Fetch the authenticated GitHub user's profile + verified primary email.

    Returns dict with keys: ``github_id``, ``email``, ``login``.
    Raises 400 if no verified primary email is found.
    """
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }

    async with httpx.AsyncClient() as client:
        user_resp = await client.get(GITHUB_USER_URL, headers=headers)
        user_data = user_resp.json()

        github_id: int = user_data["id"]
        login: str = user_data.get("login", "")

        emails_resp = await client.get(GITHUB_EMAILS_URL, headers=headers)
        emails = emails_resp.json()

    verified_primary = next(
        (e["email"] for e in emails if e.get("primary") and e.get("verified")),
        None,
    )
    if not verified_primary:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A verified GitHub email is required.",
        )
    return {
        "github_id": github_id,
        "email": verified_primary,
        "login": login,
    }

