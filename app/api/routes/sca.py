"""Reverse-proxy router that forwards /sca/* requests to the SCA microservice."""

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.dependencies import inject_user_github_token

router = APIRouter()

UPSTREAM = settings.SCA_SERVICE_URL.rstrip("/")


@router.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy_sca(path: str, request: Request):
    """Forward the incoming request to the SCA service and relay the response."""
    url = f"{UPSTREAM}{settings.API_V1_STR}/sca/{path}"

    headers = dict(request.headers)
    headers.pop("host", None)

    # For direct POST /sca/scan calls, forward the logged-in user's encrypted
    # GitHub token as an internal header so private repositories can be cloned.
    if request.method.upper() == "POST" and path.strip("/").lower() == "scan":
        await inject_user_github_token(headers)

    client: httpx.AsyncClient = request.app.state.http_client

    try:
        upstream_response = await client.request(
            method=request.method,
            url=url,
            headers=headers,
            params=dict(request.query_params),
            content=await request.body(),
            timeout=300.0,
        )
    except httpx.ConnectError:
        return JSONResponse(
            status_code=503,
            content={
                "detail": "SCA service is unavailable. Please ensure it is running.",
                "service_url": UPSTREAM,
            },
        )
    except httpx.TimeoutException:
        return JSONResponse(
            status_code=504,
            content={"detail": "SCA service timed out."},
        )
    except httpx.RequestError:
        return JSONResponse(
            status_code=502,
            content={"detail": "Error communicating with SCA service."},
        )

    excluded_headers = {"content-encoding", "content-length", "transfer-encoding"}
    response_headers = {
        k: v
        for k, v in upstream_response.headers.items()
        if k.lower() not in excluded_headers
    }

    return Response(
        content=upstream_response.content,
        status_code=upstream_response.status_code,
        headers=response_headers,
    )
