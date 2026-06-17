"""DefexHunter ML Service — FastAPI application entry point."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.routes.api_router import api_router
from .core.config import settings
from .logic.predictor import load_ensemble

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s  [%(name)s] %(message)s",
)
logger = logging.getLogger("ml.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load the ensemble bundle once at startup and release on shutdown."""
    try:
        bundle = load_ensemble(settings.ENSEMBLE_PATH)
        app.state.ensemble = bundle
        weights = settings.ensemble_weights_tuple
        logger.info(
            "Ensemble ready  rf=%s  xgb=%s  svm=%s  weights=(%.1f, %.1f, %.1f)",
            type(bundle["rf_model"]).__name__,
            type(bundle["xgb_model"]).__name__,
            type(bundle["svm_model"]).__name__,
            *weights,
        )
    except FileNotFoundError as exc:
        logger.warning(
            "%s — service will start in degraded mode. "
            "Place v1.pkl at '%s' and restart.",
            exc,
            Path(settings.ENSEMBLE_PATH).resolve(),
        )
        app.state.ensemble = None
    except Exception as exc:
        logger.error("Failed to load ensemble bundle: %s", exc, exc_info=True)
        app.state.ensemble = None

    yield

    logger.info("ML service shutting down.")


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
    """Health check — also reports whether the ensemble is loaded."""
    ensemble_loaded = app.state.ensemble is not None
    return {
        "status": "ok" if ensemble_loaded else "degraded",
        "version": settings.VERSION,
        "ensemble_loaded": ensemble_loaded,
        "ensemble_path": settings.ENSEMBLE_PATH,
        "ensemble_weights": settings.ENSEMBLE_WEIGHTS,
    }
