from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, status

from app.core.config import settings

GITHUB_AUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_OAUTH_SCOPE = "repo"
GITHUB_API_VERSION = "2022-11-28"


async def _request(method: str, url: str, **kwargs) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            return await client.request(method, url, **kwargs)
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub is temporarily unreachable.",
        ) from exc


def _json_object(response: httpx.Response) -> dict:
    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub returned an invalid response.",
        ) from exc
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub returned an invalid response.",
        )
    return payload


def _raise_github_status(response: httpx.Response, detail: str) -> None:
    if response.status_code == 429:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub rate limit exceeded. Please try again later.",
        )
    mapped_status = {
        400: status.HTTP_400_BAD_REQUEST,
        401: status.HTTP_401_UNAUTHORIZED,
        403: status.HTTP_403_FORBIDDEN,
        404: status.HTTP_404_NOT_FOUND,
    }.get(response.status_code, status.HTTP_502_BAD_GATEWAY)
    raise HTTPException(status_code=mapped_status, detail=detail)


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
    if code_challenge:
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"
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


def get_github_connect_url(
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
    if code_verifier:
        payload["code_verifier"] = code_verifier

    response = await _request(
        "POST",
        GITHUB_TOKEN_URL,
        data=payload,
        headers={"Accept": "application/json"},
    )

    if response.status_code != 200:
        _raise_github_status(response, "GitHub token exchange failed.")

    data = _json_object(response)
    access_token = data.get("access_token")
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to obtain GitHub access token.",
        )

    return access_token


async def get_github_user(access_token: str) -> dict:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
    }

    user_response = await _request("GET", GITHUB_USER_URL, headers=headers)

    if user_response.status_code != 200:
        _raise_github_status(user_response, "GitHub user lookup failed.")

    user_data = _json_object(user_response)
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

    response = await _request(
        "DELETE",
        f"https://api.github.com/applications/{settings.GITHUB_CLIENT_ID}/token",
        auth=(settings.GITHUB_CLIENT_ID, settings.GITHUB_CLIENT_SECRET),
        json={"access_token": access_token},
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
        },
    )

    if response.status_code not in {204, 404, 401}:
        _raise_github_status(response, "GitHub token revocation failed.")
