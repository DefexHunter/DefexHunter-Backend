import sys
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.core.config import settings

# Check if running in a test environment
is_testing = "pytest" in sys.modules

# Create async engine
engine = create_async_engine(
    settings.async_database_url,
    pool_pre_ping=True,
    poolclass=NullPool if is_testing else None,
)

# Session factory
SessionLocal = async_sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

# Base class for models
class Base(DeclarativeBase):
    pass
