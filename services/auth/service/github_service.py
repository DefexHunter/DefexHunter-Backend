from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, status

from app.core.config import settings

GITHUB_AUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_OAUTH_SCOPE = "repo"


def _build_auth_params(redirect_uri: str, state: str | None = None) -> dict[str, str]:
    """Return common GitHub OAuth authorization query parameters."""
    params: dict[str, str] = {
        "client_id": settings.GITHUB_CLIENT_ID,
        "redirect_uri": redirect_uri,
        # "repo" is required so private repositories can be listed/cloned.
        "scope": GITHUB_OAUTH_SCOPE,
    }
    if state:
        params["state"] = state
    return params


def get_github_auth_url(state: str | None = None) -> str:
    """Build the GitHub OAuth authorization URL."""
    params = _build_auth_params(settings.GITHUB_REDIRECT_URI, state)
    return f"{GITHUB_AUTH_URL}?{urlencode(params)}"


def get_github_connect_url(state: str | None = None) -> str:
    """Build the GitHub OAuth URL for the *connect* flow (logged-in user)."""
    params = _build_auth_params(
        settings.GITHUB_CONNECT_REDIRECT_URI or settings.GITHUB_REDIRECT_URI,
        state,
    )
    return f"{GITHUB_AUTH_URL}?{urlencode(params)}"


async def exchange_code_for_token(code: str, redirect_uri: str | None = None) -> str:
    """Exchange an authorization code for a GitHub access token."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            GITHUB_TOKEN_URL,
            data={
                "client_id": settings.GITHUB_CLIENT_ID,
                "client_secret": settings.GITHUB_CLIENT_SECRET,
                "code": code,
                "redirect_uri": redirect_uri or settings.GITHUB_REDIRECT_URI,
            },
            headers={"Accept": "application/json"},
        )

        if response.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="GitHub token exchange failed.",
            )

        data = response.json()
        access_token = data.get("access_token")
        if not access_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Failed to obtain GitHub access token.",
            )
        return access_token


async def get_github_user(access_token: str) -> dict:
    """Fetch the authenticated GitHub user's profile.

    Returns dict with keys: ``github_id``, ``login``.
    No email is fetched — username is derived from the GitHub login.
    """
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }

    async with httpx.AsyncClient() as client:
        user_resp = await client.get(GITHUB_USER_URL, headers=headers)

    if user_resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"GitHub API returned {user_resp.status_code} while fetching user profile.",
        )

    user_data = user_resp.json()

    github_id: int = user_data.get("id")
    login: str = user_data.get("login", "")

    if not github_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not retrieve GitHub user information.",
        )

    return {
        "github_id": github_id,
        "login": login,
    }




