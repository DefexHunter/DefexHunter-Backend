"""SCA service HTTP client for the project service.

Wraps communication with the SCA microservice, mirroring the pattern of
ml_client.py.  The caller passes the shared ``httpx.AsyncClient`` from
``request.app.state.http_client``.
"""

import uuid
from typing import Any

import httpx
from fastapi import HTTPException, status


async def start_scan(
    client: httpx.AsyncClient,
    sca_base_url: str,
    api_prefix: str,
    repo_full_name: str,
    github_token: str | None = None,
    language: str | None = None,
    enable_llm: bool = True,
    llm_workers: int = 6,
    branch: str | None = None,
    commit_sha: str | None = None,
) -> dict[str, Any]:
    """Trigger a new SCA scan for a GitHub repository.

    Returns the SCA ``ScanCreatedResponse`` dict (scan_id, status, message).
    """
    url = f"{sca_base_url.rstrip('/')}{api_prefix}/sca/scan"
    payload: dict[str, Any] = {
        "source": f"https://github.com/{repo_full_name}",
        "source_type": "github",
        "enable_llm": enable_llm,
        "llm_workers": llm_workers,
    }
    if language:
        payload["language"] = language
    if branch:
        payload["branch"] = branch
    if commit_sha:
        payload["commit_sha"] = commit_sha

    headers: dict[str, str] | None = None
    if github_token:
        # Internal service-to-service header (not persisted in SCA DB).
        headers = {"X-GitHub-Token": github_token}

    try:
        response = await client.post(
            url,
            json=payload,
            headers=headers,
            timeout=60.0,
        )
    except httpx.ConnectError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"SCA service is unavailable at {sca_base_url}.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="SCA service timed out.",
        )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Error communicating with SCA service: {exc}",
        )

    if response.status_code not in (200, 201, 202):
        raise HTTPException(
            status_code=response.status_code,
            detail=response.json().get("detail", "SCA service returned an error."),
        )

    return response.json()


async def get_scan_status(
    client: httpx.AsyncClient,
    sca_base_url: str,
    api_prefix: str,
    scan_id: str,
) -> dict[str, Any]:
    """Poll the SCA service for scan results.

    Returns the full ``ScanStatusResponse`` dict including fuzzy_inputs,
    statistics, and issues when the scan is complete.
    """
    url = f"{sca_base_url.rstrip('/')}{api_prefix}/sca/scan/{scan_id}"

    try:
        response = await client.get(url, timeout=30.0)
    except httpx.ConnectError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"SCA service is unavailable at {sca_base_url}.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="SCA service timed out.",
        )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Error communicating with SCA service: {exc}",
        )

    if response.status_code != 200:
        raise HTTPException(
            status_code=response.status_code,
            detail=response.json().get("detail", "SCA service returned an error."),
        )

    return response.json()
