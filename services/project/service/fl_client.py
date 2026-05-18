"""FL (Fuzzy Logic) service HTTP client for the project service.

Wraps communication with the FL microservice, mirroring the pattern of
ml_client.py.  The caller passes the shared ``httpx.AsyncClient`` from
``request.app.state.http_client``.
"""

import uuid
from typing import Any

import httpx
from fastapi import HTTPException, status


async def assess_risk(
    client: httpx.AsyncClient,
    fl_base_url: str,
    api_prefix: str,
    project_id: uuid.UUID,
    files: list[dict[str, Any]],
) -> dict[str, Any]:
    """Send ML predictions + per-file SCA scores to the FL service for risk assessment.

    Args:
        client:      Shared ``httpx.AsyncClient``.
        fl_base_url: Base URL of the FL microservice, e.g. ``http://fl:8004``.
        api_prefix:  API version prefix, e.g. ``/api/v1``.
        project_id:  UUID of the project.
        files:       List of dicts, each containing ``file_path``,
                     ``defect_probability``, ``alert_severity``, and
                     ``security_severity``.

    Returns:
        Parsed JSON dict from the FL service matching ``RiskAssessmentResponse``.
    """
    url = f"{fl_base_url.rstrip('/')}{api_prefix}/fl/assess"
    payload = {
        "project_id": str(project_id),
        "files": files,
    }

    try:
        response = await client.post(url, json=payload, timeout=60.0)
    except httpx.ConnectError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"FL service is unavailable at {fl_base_url}.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="FL service timed out.",
        )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Error communicating with FL service: {exc}",
        )

    if response.status_code != 200:
        raise HTTPException(
            status_code=response.status_code,
            detail=response.json().get("detail", "FL service returned an error."),
        )

    return response.json()
