"""Reverse-proxy router that forwards /fl/* requests to the FL microservice."""

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.core.config import settings

router = APIRouter()

UPSTREAM = settings.FL_SERVICE_URL.rstrip("/")


@router.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy_fl(path: str, request: Request):
    """Forward the incoming request to the FL service and relay the response."""
    if path == "health":
        url = f"{UPSTREAM}/health"
    else:
        url = f"{UPSTREAM}{settings.API_V1_STR}/fl/{path}"

    headers = dict(request.headers)
    headers.pop("host", None)

    client: httpx.AsyncClient = request.app.state.http_client

    try:
        upstream_response = await client.request(
            method=request.method,
            url=url,
            headers=headers,
            params=dict(request.query_params),
            content=await request.body(),
            timeout=60.0,
        )
    except httpx.ConnectError:
        return JSONResponse(
            status_code=503,
            content={
                "detail": "FL service is unavailable. Please ensure it is running.",
                "service_url": UPSTREAM,
            },
        )
    except httpx.TimeoutException:
        return JSONResponse(
            status_code=504,
            content={"detail": "FL service timed out."},
        )
    except httpx.RequestError:
        return JSONResponse(
            status_code=502,
            content={"detail": "Error communicating with FL service."},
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
