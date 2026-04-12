"""DefexHunter FL Service — FastAPI application entry point."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.routes.api_router import api_router
from .core.config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s  [%(name)s] %(message)s",
)
logger = logging.getLogger("fl.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Service lifespan — no persistent state required.

    The fuzzy inference engine is built per-request from the submitted
    file data, so there is nothing to initialise at startup.
    """
    logger.info("FL service starting up (engine is per-request).")
    yield
    logger.info("FL service shutting down.")


def create_application() -> FastAPI:
    application = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        openapi_url=f"{settings.API_V1_STR}/openapi.json",
        lifespan=lifespan,
    )

    if settings.BACKEND_CORS_ORIGINS:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=[str(o) for o in settings.BACKEND_CORS_ORIGINS],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    application.include_router(api_router, prefix=settings.API_V1_STR)

    return application


app = create_application()


@app.get("/health", tags=["Health"])
async def health_check():
    """Health check — engine is always available (built per-request, no startup dep)."""
    return {
        "status": "ok",
        "version": settings.VERSION,
        "engine_loaded": True,
    }
