"""ML service HTTP client for the project service.

Wraps all communication with the ML microservice, mirroring the pattern of
github_client.py. The caller is responsible for passing the shared
``httpx.AsyncClient`` from ``request.app.state.http_client``.
"""

import uuid
from typing import Any

import httpx
from fastapi import HTTPException, status


async def predict(
    client: httpx.AsyncClient,
    ml_base_url: str,
    api_prefix: str,
    project_id: uuid.UUID,
    files: list[dict[str, Any]],
) -> dict[str, Any]:
    """Send a batch of file metrics to the ML service and return the prediction response.

    Args:
        client:       Shared ``httpx.AsyncClient`` from ``app.state.http_client``.
        ml_base_url:  Base URL of the ML microservice, e.g. ``http://ml-app:8003``.
        api_prefix:   API version prefix, e.g. ``/api/v1``.
        project_id:   UUID of the project (echoed back in the ML response).
        files:        List of ``{"file_path": str, "metrics": dict}`` items.

    Returns:
        Parsed JSON dict from the ML service matching ``PredictionResponse``.

    Raises:
        HTTPException 503 if the ML service is unreachable.
        HTTPException 504 if the ML service times out.
        HTTPException 502 for any other transport-level error.
        HTTPException with the ML service's own status code for non-200 responses.
    """
    url = f"{ml_base_url.rstrip('/')}{api_prefix}/ml/predict"
    payload = {
        "project_id": str(project_id),
        "files": files,
    }

    try:
        response = await client.post(url, json=payload, timeout=60.0)
    except httpx.ConnectError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "ML service is unavailable. "
                f"Ensure the ml-service is running at {ml_base_url}."
            ),
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="ML service timed out.",
        )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Error communicating with ML service: {exc}",
        )

    if response.status_code != 200:
        # Try to extract a useful error message from the ML service without assuming
        # that the response body is always JSON.
        default_detail: str = "ML service returned an error."
        detail: Any = default_detail

        content_type = response.headers.get("content-type", "")
        if "application/json" in content_type.lower():
            try:
                data = response.json()
            except ValueError:
                # Body is not valid JSON; fall back to text if available.
                text = (response.text or "").strip()
                if text:
                    detail = text
            else:
                if isinstance(data, dict):
                    detail = data.get("detail", default_detail)
                else:
                    # Non-dict JSON; use it directly as detail.
                    detail = data
        else:
            # Non-JSON response; use plain text body if present.
            text = (response.text or "").strip()
            if text:
                detail = text

        raise HTTPException(
            status_code=response.status_code,
            detail=detail,
        )

    return response.json()
