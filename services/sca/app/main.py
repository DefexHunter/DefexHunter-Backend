from contextlib import asynccontextmanager
import asyncio
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from .core.config import settings
from .api.routes.api_router import api_router
from .db.session import engine, Base
from .logic.codeql_runtime import ensure_cache_dirs, validate_codeql_pack_installation
from .logic.llm import close_llm_client

logger = logging.getLogger("sca.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.SCA_MANAGE_SCHEMA_AT_STARTUP:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            if conn.sync_connection.dialect.name == "postgresql":
                await _ensure_scan_schema(conn)
    ensure_cache_dirs()
    await asyncio.to_thread(validate_codeql_pack_installation)
    yield
    await close_llm_client()
    await engine.dispose()


async def _ensure_scan_schema(conn) -> None:
    """Add columns introduced after the SCA service initially shipped."""
    statements = [
        "ALTER TABLE scan_analyses ADD COLUMN IF NOT EXISTS branch VARCHAR",
        "ALTER TABLE scan_analyses ADD COLUMN IF NOT EXISTS commit_sha VARCHAR",
        "ALTER TABLE scan_analyses ADD COLUMN IF NOT EXISTS cache_metadata JSON",
        "ALTER TABLE scan_analyses ADD COLUMN IF NOT EXISTS risk_ready_at TIMESTAMP WITH TIME ZONE",
        "ALTER TABLE scan_analyses ADD COLUMN IF NOT EXISTS llm_completed_at TIMESTAMP WITH TIME ZONE",
    ]
    for statement in statements:
        try:
            await conn.execute(text(statement))
        except Exception as exc:
            # Expected in restricted DB environments (insufficient DDL privileges)
            # or if table doesn't exist yet. Log and continue with remaining migrations.
            logger.warning(
                "Failed to execute schema migration statement: %s. Error: %s",
                statement,
                exc,
            )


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
            allow_origins=[str(origin) for origin in settings.BACKEND_CORS_ORIGINS],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    application.include_router(api_router, prefix=settings.API_V1_STR)

    return application


app = create_application()


@app.get("/health", tags=["Health"])
async def health_check():
    return {"status": "ok", "version": settings.VERSION}
