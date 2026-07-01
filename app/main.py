from contextlib import asynccontextmanager
from pathlib import Path
import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware import cors
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api.router import api_router
from app.core.config import settings
from app.core.logging import configure_logging
from app.modules.textual_analysis.api import limiter as requirements_limiter

import asyncio
from app.db.session import SessionLocal
from app.modules.auth import repository as auth_repository
from app.modules.scans import repository as scan_repository
from app.modules.projects import repository as project_repository

configure_logging()
logger = logging.getLogger(__name__)


async def periodic_purge_expired():
    """Periodically purge expired refresh tokens from the database (every 24 hours)."""
    while True:
        try:
            async with SessionLocal() as db:
                await auth_repository.purge_expired(db)
        except Exception:
            logger.exception("Failed to purge expired refresh tokens")
        # Sleep for 24 hours (86400 seconds)
        await asyncio.sleep(86400)


@asynccontextmanager
async def lifespan(application: FastAPI):
    async with SessionLocal() as db:
        await scan_repository.fail_incomplete_scans(db)
        await project_repository.fail_incomplete_metrics(db)

    # Start periodic refresh token purging in the background
    purge_task = asyncio.create_task(periodic_purge_expired())

    yield

    # Clean up background task on shutdown
    purge_task.cancel()
    try:
        await purge_task
    except asyncio.CancelledError:
        pass



def create_application() -> FastAPI:
    application = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        openapi_url=f"{settings.API_V1_STR}/openapi.json",
        lifespan=lifespan,
    )

    cors_origins = list({
        settings.FRONTEND_URL.rstrip("/"),
        *[origin.rstrip("/") for origin in settings.BACKEND_CORS_ORIGINS],
    })
    application.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
        max_age=600,
    )

    application.state.limiter = requirements_limiter
    application.add_exception_handler(
        RateLimitExceeded,
        _rate_limit_exceeded_handler,
    )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(request, exc: RequestValidationError):
        errors = []
        for err in exc.errors():
            loc = err.get("loc", [])
            field = loc[-1] if loc else "field"
            err_type = err.get("type", "value_error")
            original_msg = err.get("msg", "")

            # Formulate a clean, descriptive message
            if err_type == "missing" or original_msg == "Field required":
                msg = f"{field}: Field is required and cannot be empty."
                err_type = "missing"
            else:
                msg = f"{field}: {original_msg}"

            errors.append({
                "type": err_type,
                "msg": msg
            })
        return JSONResponse(
            status_code=422,
            content={"detail": errors}
        )

    profile_dir = Path(settings.PROFILE_PICTURE_DIR)
    profile_dir.mkdir(parents=True, exist_ok=True)

    application.include_router(api_router, prefix=settings.API_V1_STR)
    return application


app = create_application()


@app.get("/health", tags=["Health"])
async def health_check():
    return {"status": "ok", "version": settings.VERSION}
