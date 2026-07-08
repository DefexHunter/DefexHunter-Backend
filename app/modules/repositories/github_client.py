"""GitHub API helpers used by app-side project services."""

import logging
import httpx
from fastapi import HTTPException, status

logger = logging.getLogger("app.modules.repositories.github_client")

_GITHUB_API = "https://api.github.com"


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


async def list_repos(token: str) -> list[dict]:
    """Return public repos visible to the authenticated user."""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{_GITHUB_API}/user/repos",
                headers=_headers(token),
                params={
                    "type": "public",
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

    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to fetch repositories from GitHub.",
        )
    return response.json()


async def get_repo(token: str, owner: str, repo: str) -> dict:
    """Return repository metadata for visibility checks."""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{_GITHUB_API}/repos/{owner}/{repo}",
                headers=_headers(token),
            )
    except httpx.RequestError as exc:
        logger.error(f"GitHub API connection error in get_repo: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub API is unreachable or request timed out. Please try again later.",
        )

    if response.status_code == 404:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{owner}/{repo}' not found or not accessible.",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to fetch repository details from GitHub.",
        )
    return response.json()


async def list_branches(token: str, owner: str, repo: str) -> list[dict]:
    """Return branches for a given repository."""
    try:
        async with httpx.AsyncClient() as client:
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

    if response.status_code == 404:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{owner}/{repo}' not found or not accessible.",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to fetch branches from GitHub.",
        )
    return response.json()


async def get_branch(token: str, owner: str, repo: str, branch: str) -> dict:
    """Return details for a specific branch, including the latest commit SHA."""
    try:
        async with httpx.AsyncClient() as client:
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

    if response.status_code == 404:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Branch '{branch}' not found in '{owner}/{repo}'.",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to fetch branch details from GitHub.",
        )
    return response.json()


async def get_file_content(token: str, owner: str, repo: str, path: str, ref: str | None) -> dict | list[dict]:
    """Return file content metadata from GitHub (Contents API). Can return list if directory."""
    params = {"ref": ref} if ref else None
    try:
        async with httpx.AsyncClient() as client:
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

    if response.status_code == 404:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File '{path}' not found in '{owner}/{repo}'.",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to fetch file content from GitHub.",
        )
    return response.json()
