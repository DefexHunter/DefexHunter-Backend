from typing import AsyncGenerator

from fastapi import Request

from app.db.session import SessionLocal


def get_ensemble(request: Request) -> dict | None:
    """FastAPI dependency that returns the loaded ensemble bundle from app state.

    Returns None if the bundle failed to load at startup (service runs in
    degraded mode and /predict will return 503).
    """
    return request.app.state.ensemble


async def get_db() -> AsyncGenerator:
    async with SessionLocal() as session:
        yield session
