import uuid
from typing import AsyncGenerator, cast

from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_token, decrypt_github_token, JWTError
from app.db.session import SessionLocal
from app.modules.auth.models import User, UserRole
from app.modules.auth import repository as auth_repository

# Enforces that every protected endpoint receives "Authorization: Bearer <token>".
# auto_error=True means FastAPI will return 403 automatically if the header is absent.
_bearer = HTTPBearer(auto_error=True)


def get_ensemble(request: Request) -> dict | None:
    """FastAPI dependency that returns the loaded ensemble bundle from app state.

    Returns None if the bundle failed to load at startup (service runs in
    degraded mode and /predict will return 503).
    """
    return request.app.state.ensemble

async def get_db() -> AsyncGenerator:
    async with SessionLocal() as session:
        yield session


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Extract and validate the access token from the Authorization: Bearer header."""
    token = credentials.credentials
    try:
        payload = decode_token(token)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await auth_repository.get_by_id(db, uuid.UUID(user_id))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def extract_bearer_token(headers: dict[str, str]) -> str | None:
    """Extract bearer token from request headers without raising."""
    auth = headers.get("authorization", "")
    if not auth:
        return None

    prefix = "bearer "
    if not auth.lower().startswith(prefix):
        return None

    token = auth[len(prefix):].strip()
    return token or None


async def inject_user_github_token(headers: dict[str, str]) -> None:
    """Best-effort injection of X-GitHub-Token for SCA private-repo scans."""
    if headers.get("x-github-token"):
        return

    bearer = extract_bearer_token(headers)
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
            user = await auth_repository.get_by_id(db, uuid.UUID(user_id))
            encrypted_token = cast(str | None, user.github_token_encrypted) if user else None
            if not encrypted_token:
                return

            headers["x-github-token"] = decrypt_github_token(encrypted_token)
    except (ValueError, JWTError):
        return
    except Exception:
        return


def require_role(*roles: UserRole):
    """Return a dependency that checks the current user has one of the specified roles.

    Usage::

        @router.get("/admin", dependencies=[Depends(require_role(UserRole.ADMIN))])
    """

    async def _role_checker(
        current_user: User = Depends(get_current_user),
    ) -> User:
        if current_user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions.",
            )
        return current_user

    return _role_checker
