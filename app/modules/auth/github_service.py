import logging
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, status

from app.core.config import settings

logger = logging.getLogger("app.modules.auth.github_service")

GITHUB_AUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_OAUTH_SCOPE = "public_repo"
GITHUB_API_VERSION = "2022-11-28"


def _build_auth_params(
    redirect_uri: str,
    state: str | None = None,
    code_challenge: str | None = None,
) -> dict[str, str]:
    params: dict[str, str] = {
        "client_id": settings.GITHUB_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "scope": GITHUB_OAUTH_SCOPE,
    }
    if state:
        params["state"] = state
    return params


def get_github_auth_url(
    state: str | None = None,
    code_challenge: str | None = None,
) -> str:
    params = _build_auth_params(
        settings.GITHUB_REDIRECT_URI,
        state,
        code_challenge,
    )
    return f"{GITHUB_AUTH_URL}?{urlencode(params)}"


async def exchange_code_for_token(
    code: str,
    redirect_uri: str | None = None,
    code_verifier: str | None = None,
) -> str:
    payload = {
        "client_id": settings.GITHUB_CLIENT_ID,
        "client_secret": settings.GITHUB_CLIENT_SECRET,
        "code": code,
        "redirect_uri": redirect_uri or settings.GITHUB_REDIRECT_URI,
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            GITHUB_TOKEN_URL,
            data=payload,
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
        github_error = data.get("error")
        github_description = data.get("error_description")
        if github_error or github_description:
            logger.warning(
                "GitHub OAuth token response did not include an access token: %s - %s",
                github_error or "unknown_error",
                github_description or "No error_description returned.",
            )
            detail = github_description or github_error
        else:
            logger.warning("GitHub OAuth token response did not include an access token.")
            detail = "Failed to obtain GitHub access token."
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )

    return access_token


async def get_github_user(access_token: str) -> dict:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
    }

    async with httpx.AsyncClient() as client:
        user_response = await client.get(GITHUB_USER_URL, headers=headers)

    if user_response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"GitHub API returned {user_response.status_code} "
                "while fetching user profile."
            ),
        )

    user_data = user_response.json()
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


async def revoke_oauth_token(access_token: str) -> None:
    if not settings.GITHUB_CLIENT_ID or not settings.GITHUB_CLIENT_SECRET:
        return

    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.delete(
            f"https://api.github.com/applications/{settings.GITHUB_CLIENT_ID}/token",
            auth=(settings.GITHUB_CLIENT_ID, settings.GITHUB_CLIENT_SECRET),
            json={"access_token": access_token},
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": GITHUB_API_VERSION,
            },
        )

    if response.status_code not in {204, 404, 401}:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub token revocation failed.",
        )
