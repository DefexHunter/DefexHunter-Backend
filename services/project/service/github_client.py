"""GitHub API helpers for the project service.

All functions expect a *decrypted* GitHub personal-access-token and use
``httpx.AsyncClient`` for non-blocking HTTP calls.
"""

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
    """Return all repos visible to the authenticated user (up to 100, sorted by last push)."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/user/repos",
            headers=_headers(token),
            params={
                "type": "all",
                "per_page": 100,
                "sort": "pushed",
                "direction": "desc",
            },
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to fetch repositories from GitHub.",
            )
        return resp.json()


async def list_branches(token: str, owner: str, repo: str) -> list[dict]:
    """Return all branches for a given repo."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/branches",
            headers=_headers(token),
            params={"per_page": 100},
        )
        if resp.status_code == 404:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Repository '{owner}/{repo}' not found or not accessible.",
            )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to fetch branches from GitHub.",
            )
        return resp.json()


async def get_branch(token: str, owner: str, repo: str, branch: str) -> dict:
    """Fetch a single branch and return its data (includes latest commit SHA)."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/branches/{branch}",
            headers=_headers(token),
        )
        if resp.status_code == 404:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Branch '{branch}' not found in '{owner}/{repo}'.",
            )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to fetch branch details from GitHub.",
            )
        return resp.json()

