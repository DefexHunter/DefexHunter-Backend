"""Reverse-proxy router that forwards /sca/* requests to the SCA microservice."""

import uuid

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.security import decode_token, decrypt_github_token, JWTError
from app.db.session import SessionLocal
from services.auth.repository import user_repository

router = APIRouter()

UPSTREAM = settings.SCA_SERVICE_URL.rstrip("/")


def _extract_bearer_token(headers: dict[str, str]) -> str | None:
    auth = headers.get("authorization", "")
    if not auth:
        return None
    prefix = "bearer "
    if not auth.lower().startswith(prefix):
        return None
    token = auth[len(prefix):].strip()
    return token or None


async def _inject_user_github_token(headers: dict[str, str]) -> None:
    """Best-effort injection of X-GitHub-Token for private-repo SCA scans.

    This keeps scan requests stateless and avoids persisting GitHub tokens in
    the SCA service database. If token extraction fails for any reason, we
    silently skip injection and let upstream return its normal auth/access error.
    """
    if headers.get("x-github-token"):
        return

    bearer = _extract_bearer_token(headers)
    if not bearer:
        return

    try:
        payload = decode_token(bearer)
        if payload.get("type") != "access":
            return

        user_id = payload.get("sub")
        if not user_id:
            return

        async with SessionLocal() as db:
            user = await user_repository.get_by_id(db, uuid.UUID(user_id))
            if not user or not user.github_token_encrypted:
                return

            headers["X-GitHub-Token"] = decrypt_github_token(user.github_token_encrypted)

    except (ValueError, JWTError):
        return
    except Exception:
        return


@router.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy_sca(path: str, request: Request):
    """Forward the incoming request to the SCA service and relay the response."""
    url = f"{UPSTREAM}{settings.API_V1_STR}/sca/{path}"

    headers = dict(request.headers)
    headers.pop("host", None)

    # For direct POST /sca/scan calls, forward the logged-in user's encrypted
    # GitHub token as an internal header so private repositories can be cloned.
    if request.method.upper() == "POST" and path.strip("/").lower() == "scan":
        await _inject_user_github_token(headers)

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
