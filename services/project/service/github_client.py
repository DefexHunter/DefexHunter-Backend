"""GitHub API helpers for the project service.

All functions expect a decrypted GitHub token and use ``httpx.AsyncClient``.
"""

from datetime import datetime
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi import HTTPException, status

_GITHUB_API = "https://api.github.com"


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _raise_upstream_error(resp: httpx.Response, detail: str) -> None:
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=detail,
    )


def _parse_last_page(link_header: str | None) -> int | None:
    """Extract the last page number from an RFC-5988 Link header."""
    if not link_header:
        return None
    for part in link_header.split(","):
        section = part.strip()
        if 'rel="last"' not in section:
            continue
        if "<" not in section or ">" not in section:
            continue
        url = section.split("<", 1)[1].split(">", 1)[0]
        query = parse_qs(urlparse(url).query)
        page = query.get("page", [None])[0]
        try:
            return int(page) if page is not None else None
        except ValueError:
            return None
    return None


async def list_repos(token: str) -> list[dict]:
    """Return all repos visible to the authenticated user (up to 100, sorted by last push)."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/user/repos",
            headers=_headers(token),
            params={"per_page": 100, "sort": "pushed", "direction": "desc"},
        )
        if resp.status_code != 200:
            _raise_upstream_error(resp, "Failed to fetch repositories from GitHub.")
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
            _raise_upstream_error(resp, "Failed to fetch branches from GitHub.")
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
            _raise_upstream_error(resp, "Failed to fetch branch details from GitHub.")
        return resp.json()


async def get_repo(token: str, owner: str, repo: str) -> dict:
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}",
            headers=_headers(token),
        )
        if resp.status_code == 404:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Repository '{owner}/{repo}' not found or not accessible.",
            )
        if resp.status_code != 200:
            _raise_upstream_error(resp, "Failed to fetch repository details from GitHub.")
        return resp.json()


async def get_languages(token: str, owner: str, repo: str) -> dict[str, int]:
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/languages",
            headers=_headers(token),
        )
        if resp.status_code != 200:
            _raise_upstream_error(resp, "Failed to fetch language distribution from GitHub.")
        return resp.json()


async def get_total_commits(token: str, owner: str, repo: str, branch: str) -> int:
    """Estimate total commits by using per_page=1 and parsing Link:last."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/commits",
            headers=_headers(token),
            params={"sha": branch, "per_page": 1, "page": 1},
        )
        if resp.status_code != 200:
            _raise_upstream_error(resp, "Failed to fetch commit count from GitHub.")

        last_page = _parse_last_page(resp.headers.get("Link"))
        if last_page is not None:
            return last_page
        data = resp.json()
        return len(data)


async def list_commits_since(
    token: str,
    owner: str,
    repo: str,
    branch: str,
    since: datetime,
    max_pages: int = 10,
) -> list[dict]:
    commits: list[dict] = []
    async with httpx.AsyncClient() as client:
        for page in range(1, max_pages + 1):
            resp = await client.get(
                f"{_GITHUB_API}/repos/{owner}/{repo}/commits",
                headers=_headers(token),
                params={
                    "sha": branch,
                    "since": since.replace(microsecond=0).isoformat() + "Z",
                    "per_page": 100,
                    "page": page,
                },
            )
            if resp.status_code != 200:
                _raise_upstream_error(resp, "Failed to fetch commit activity from GitHub.")
            page_items = resp.json()
            if not page_items:
                break
            commits.extend(page_items)
            if len(page_items) < 100:
                break
    return commits


async def list_top_contributors(
    token: str,
    owner: str,
    repo: str,
    limit: int = 3,
) -> list[dict]:
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/contributors",
            headers=_headers(token),
            params={"per_page": max(1, min(limit, 100)), "anon": "true"},
        )
        if resp.status_code != 200:
            _raise_upstream_error(resp, "Failed to fetch contributors from GitHub.")
        return resp.json()


async def get_contributor_count(token: str, owner: str, repo: str) -> int:
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/contributors",
            headers=_headers(token),
            params={"per_page": 1, "anon": "true"},
        )
        if resp.status_code != 200:
            _raise_upstream_error(resp, "Failed to fetch contributor count from GitHub.")
        last_page = _parse_last_page(resp.headers.get("Link"))
        if last_page is not None:
            return last_page
        data = resp.json()
        return len(data)


async def get_issues_pr_stats(token: str, owner: str, repo: str) -> dict[str, int]:
    async with httpx.AsyncClient() as client:
        queries = {
            "open_issues": f"repo:{owner}/{repo} type:issue state:open",
            "open_prs": f"repo:{owner}/{repo} type:pr state:open",
            "merged_prs": f"repo:{owner}/{repo} type:pr is:merged",
        }

        results: dict[str, int] = {}
        for key, query in queries.items():
            resp = await client.get(
                f"{_GITHUB_API}/search/issues",
                headers=_headers(token),
                params={"q": query, "per_page": 1},
            )
            if resp.status_code != 200:
                _raise_upstream_error(resp, "Failed to fetch issue/PR stats from GitHub.")
            results[key] = int(resp.json().get("total_count", 0))

    return results


async def list_recent_events(
    token: str,
    owner: str,
    repo: str,
    limit: int = 10,
) -> list[dict]:
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/events",
            headers=_headers(token),
            params={"per_page": max(1, min(limit, 100))},
        )
        if resp.status_code != 200:
            _raise_upstream_error(resp, "Failed to fetch repository activity feed from GitHub.")
        return resp.json()


async def get_files_count(token: str, owner: str, repo: str, branch: str) -> int | None:
    """Return count of files by traversing git tree recursively.

    GitHub may reject very large trees; in that case return None.
    """
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_GITHUB_API}/repos/{owner}/{repo}/git/trees/{branch}",
            headers=_headers(token),
            params={"recursive": 1},
        )
        if resp.status_code in (403, 409, 422):
            return None
        if resp.status_code != 200:
            _raise_upstream_error(resp, "Failed to fetch repository files count from GitHub.")
        tree = resp.json().get("tree", [])
        return sum(1 for item in tree if item.get("type") == "blob")


