"""GitHub API helpers used by app-side project services."""

import httpx
from fastapi import HTTPException, status

_GITHUB_API = "https://api.github.com"


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


async def list_repos(token: str) -> list[dict]:
    """Return repos visible to the authenticated user."""
    async with httpx.AsyncClient() as client:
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
    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to fetch repositories from GitHub.",
        )
    return response.json()


async def list_branches(token: str, owner: str, repo: str) -> list[dict]:
    """Return branches for a given repository."""
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/branches",
            headers=_headers(token),
            params={"per_page": 100},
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
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/branches/{branch}",
            headers=_headers(token),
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


async def get_file_content(token: str, owner: str, repo: str, path: str, ref: str | None) -> dict:
    """Return file content metadata from GitHub (Contents API)."""
    params = {"ref": ref} if ref else None
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/contents/{path}",
            headers=_headers(token),
            params=params,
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
