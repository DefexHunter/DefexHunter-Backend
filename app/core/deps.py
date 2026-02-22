from typing import AsyncGenerator
from app.db.session import SessionLocal

async def get_db() -> AsyncGenerator:
    """Dependency for getting async session."""
    async with SessionLocal() as session:
        yield session
