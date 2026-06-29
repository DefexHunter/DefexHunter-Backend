"""GitHub API helpers used by app-side project services."""

import logging
import httpx
from fastapi import HTTPException, status

logger = logging.getLogger("app.modules.repositories.github_client")

_GITHUB_API = "https://api.github.com"
_TIMEOUT = 30.0


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _check_response(response: httpx.Response, *, not_found: str | None = None) -> None:
    if response.status_code == 404 and not_found:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found)
    if response.status_code in {401, 403}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="GitHub credentials are invalid or lack permission. Reconnect GitHub.",
        )
    if response.status_code == 429:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub rate limit exceeded. Please try again later.",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub returned an unexpected response.",
        )


def _json(response: httpx.Response, expected_type: type | tuple[type, ...]):
    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub returned an invalid response.",
        ) from exc
    if not isinstance(payload, expected_type):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub returned an invalid response.",
        )
    return payload


async def list_repos(token: str) -> list[dict]:
    """Return repos visible to the authenticated user."""
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.get(
                f"{_GITHUB_API}/user/repos",
                headers=_headers(token),
                params={
                    "type": "all",
                    "per_page": 100,
                    "sort": "pushed",
                    "direction": "desc",
                },
            )
    except httpx.RequestError as exc:
        logger.error(f"GitHub API connection error in list_repos: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub API is unreachable or request timed out. Please try again later.",
        )

    _check_response(response)
    return _json(response, list)


async def list_branches(token: str, owner: str, repo: str) -> list[dict]:
    """Return branches for a given repository."""
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.get(
                f"{_GITHUB_API}/repos/{owner}/{repo}/branches",
                headers=_headers(token),
                params={"per_page": 100},
            )
    except httpx.RequestError as exc:
        logger.error(f"GitHub API connection error in list_branches: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub API is unreachable or request timed out. Please try again later.",
        )

    _check_response(response, not_found=f"Repository '{owner}/{repo}' not found or not accessible.")
    return _json(response, list)


async def get_branch(token: str, owner: str, repo: str, branch: str) -> dict:
    """Return details for a specific branch, including the latest commit SHA."""
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.get(
                f"{_GITHUB_API}/repos/{owner}/{repo}/branches/{branch}",
                headers=_headers(token),
            )
    except httpx.RequestError as exc:
        logger.error(f"GitHub API connection error in get_branch: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub API is unreachable or request timed out. Please try again later.",
        )

    _check_response(response, not_found=f"Branch '{branch}' not found in '{owner}/{repo}'.")
    return _json(response, dict)


async def get_file_content(token: str, owner: str, repo: str, path: str, ref: str | None) -> dict | list[dict]:
    """Return file content metadata from GitHub (Contents API). Can return list if directory."""
    params = {"ref": ref} if ref else None
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.get(
                f"{_GITHUB_API}/repos/{owner}/{repo}/contents/{path}",
                headers=_headers(token),
                params=params,
            )
    except httpx.RequestError as exc:
        logger.error(f"GitHub API connection error in get_file_content: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub API is unreachable or request timed out. Please try again later.",
        )

    _check_response(response, not_found=f"File '{path}' not found in '{owner}/{repo}'.")
    payload = _json(response, (dict, list))
    return payload
