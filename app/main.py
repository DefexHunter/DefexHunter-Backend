from contextlib import asynccontextmanager
import logging
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.core.config import settings
from app.api.routes.api_router import api_router

# Configure root logger so that all INFO+ messages are visible in container logs.
logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s  [%(name)s] %(message)s",
)


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.http_client = httpx.AsyncClient()
    yield
    await application.state.http_client.aclose()


def create_application() -> FastAPI:
    application = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        openapi_url=f"{settings.API_V1_STR}/openapi.json",
        lifespan=lifespan,
    )

    cors_origins = list({
        settings.FRONTEND_URL.rstrip("/"),
        *[o.rstrip("/") for o in settings.BACKEND_CORS_ORIGINS],
    })

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
        max_age=600,
    )

    # Serve stored profile pictures as static files so relative URLs work in browsers.
    profile_dir = Path(settings.PROFILE_PICTURE_DIR)
    profile_dir.mkdir(parents=True, exist_ok=True)
    application.mount(
        "/profile_pictures",
        StaticFiles(directory=profile_dir, html=False),
        name="profile_pictures",
    )

    application.include_router(api_router, prefix=settings.API_V1_STR)

    return application


app = create_application()


@app.get("/health", tags=["Health"])
async def health_check():
    return {"status": "ok", "version": settings.VERSION}
