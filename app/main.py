from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api.router import api_router
from app.core.config import settings
from app.core.logging import configure_logging
from services.ml.app.service import load_runtime_bundle
from services.project.service.adapters import (
    InProcessPredictionAdapter,
    InProcessRiskAdapter,
    StaticAnalysisAdapter,
)
from services.requirements_analysis.app.api.routes.requirements import (
    limiter as requirements_limiter,
)

configure_logging()


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.http_client = httpx.AsyncClient()
    try:
        application.state.ensemble = load_runtime_bundle()
    except FileNotFoundError:
        application.state.ensemble = None
    except Exception:
        application.state.ensemble = None

    application.state.prediction_service = InProcessPredictionAdapter(
        lambda: application.state.ensemble
    )
    application.state.risk_service = InProcessRiskAdapter()
    application.state.static_analysis_service = StaticAnalysisAdapter(
        client_getter=lambda: application.state.http_client,
        sca_base_url=settings.SCA_SERVICE_URL,
        api_prefix=settings.API_V1_STR,
    )

    application.state.prediction_port = application.state.prediction_service
    application.state.risk_port = application.state.risk_service
    application.state.static_analysis_port = application.state.static_analysis_service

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
