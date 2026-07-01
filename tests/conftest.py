import os
import uuid
from contextlib import AsyncExitStack
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine


TEST_FERNET_KEY = "lKBWzC8qH5hxjw6hQ7vM7Y6_h2LJxH-2RWFEfW5cP6o="


def _base_database_url() -> str:
    configured = os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL")
    if configured:
        return configured

    host = os.getenv("POSTGRES_SERVER", "localhost")
    user = os.getenv("POSTGRES_USER", "postgres")
    password = os.getenv("POSTGRES_PASSWORD", "postgres")
    database = os.getenv("POSTGRES_DB", "defexhunter_db")
    port = os.getenv("POSTGRES_PORT", "5432")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{database}"


async def _create_test_database(base_url: str) -> str:
    test_name = f"defexhunter_test_{uuid.uuid4().hex[:10]}"
    url = make_url(base_url)
    admin_database = url.database if url.database and url.database != test_name else "postgres"
    admin_url = url.set(database=admin_database)
    test_url = url.set(database=test_name)

    admin_engine = create_async_engine(
        admin_url.render_as_string(hide_password=False),
        isolation_level="AUTOCOMMIT",
    )
    try:
        async with admin_engine.connect() as connection:
            await connection.execute(text(f'CREATE DATABASE "{test_name}"'))
    finally:
        await admin_engine.dispose()

    return test_url.render_as_string(hide_password=False)


async def _drop_test_database(test_url: str) -> None:
    url = make_url(test_url)
    admin_database = "postgres" if url.database != "postgres" else "template1"
    admin_url = url.set(database=admin_database)

    admin_engine = create_async_engine(
        admin_url.render_as_string(hide_password=False),
        isolation_level="AUTOCOMMIT",
    )
    try:
        async with admin_engine.connect() as connection:
            await connection.execute(
                text(
                    f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'
                )
            )
    finally:
        await admin_engine.dispose()


def _configure_environment(test_database_url: str) -> None:
    root = Path(__file__).resolve().parents[1]
    artifacts_dir = root / ".test-artifacts"
    artifacts_dir.mkdir(exist_ok=True)
    (artifacts_dir / "profile_pictures").mkdir(exist_ok=True)
    (artifacts_dir / "repos").mkdir(exist_ok=True)

    os.environ["DATABASE_URL"] = test_database_url
    os.environ.setdefault("SECRET_KEY", "test-secret-key")
    os.environ["FERNET_KEY"] = TEST_FERNET_KEY
    os.environ.setdefault("POSTGRES_SERVER", "localhost")
    os.environ.setdefault("POSTGRES_USER", "postgres")
    os.environ.setdefault("POSTGRES_PASSWORD", "postgres")
    os.environ.setdefault("POSTGRES_DB", "defexhunter_db")
    os.environ.setdefault("FRONTEND_URL", "http://localhost:5173")
    os.environ.setdefault("PROFILE_PICTURE_DIR", str(artifacts_dir / "profile_pictures"))
    os.environ.setdefault("REPO_WORKSPACE_DIR", str(artifacts_dir / "repos"))
    os.environ.setdefault("LLM_API_KEY", "test-key")


@pytest.fixture(scope="session")
def event_loop():
    import asyncio
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session")
async def app_context():
    base_url = _base_database_url()
    test_database_url = await _create_test_database(base_url)
    _configure_environment(test_database_url)

    import app.db.metadata  # noqa: F401
    from sqlalchemy.pool import NullPool
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.db import session as db_session

    db_session.engine = create_async_engine(
        test_database_url,
        poolclass=NullPool,
    )
    db_session.SessionLocal.configure(bind=db_session.engine)

    from app.db.session import Base, SessionLocal, engine
    from app.main import create_application

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    application = create_application()
    stack = AsyncExitStack()
    await stack.enter_async_context(application.router.lifespan_context(application))

    context = {
        "app": application,
        "session_factory": SessionLocal,
    }

    try:
        yield context
    finally:
        await stack.aclose()
        await engine.dispose()
        await _drop_test_database(test_database_url)


@pytest.fixture(scope="session")
def event_loop(request):
    import asyncio
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
def asyncio_default_fixture_loop_scope():
    return "session"


@pytest_asyncio.fixture(autouse=True)
async def clean_database(app_context):
    session_factory = app_context["session_factory"]
    async with session_factory() as session:
        await session.execute(
            text(
                "TRUNCATE TABLE "
                "oauth_consumed_states, oauth_exchange_codes, "
                "file_metrics, projects, refresh_tokens, users "
                "RESTART IDENTITY CASCADE"
            )
        )
        await session.commit()
    yield



@pytest_asyncio.fixture
async def client(app_context):
    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=app_context["app"])
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as async_client:
        yield async_client


@pytest_asyncio.fixture
async def session_factory(app_context):
    yield app_context["session_factory"]


@pytest.fixture
def jm1_metrics():
    return {
        "LOC_BLANK": 1,
        "BRANCH_COUNT": 2,
        "LOC_CODE_AND_COMMENT": 30,
        "LOC_COMMENTS": 4,
        "CYCLOMATIC_COMPLEXITY": 5,
        "DESIGN_COMPLEXITY": 3,
        "ESSENTIAL_COMPLEXITY": 2,
        "LOC_EXECUTABLE": 24,
        "HALSTEAD_CONTENT": 1.2,
        "HALSTEAD_DIFFICULTY": 2.3,
        "HALSTEAD_EFFORT": 10.5,
        "HALSTEAD_ERROR_EST": 0.1,
        "HALSTEAD_LENGTH": 20,
        "HALSTEAD_LEVEL": 0.5,
        "HALSTEAD_PROG_TIME": 0.7,
        "HALSTEAD_VOLUME": 30.5,
        "NUM_OPERANDS": 15,
        "NUM_OPERATORS": 12,
        "NUM_UNIQUE_OPERANDS": 8,
        "NUM_UNIQUE_OPERATORS": 6,
        "LOC_TOTAL": 35,
    }


@pytest_asyncio.fixture
async def seeded_user(session_factory):
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole

    async with session_factory() as session:
        user = User(
            username="alice",
            password_hash=hash_password("StrongPass1!"),
            role=UserRole.USER,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user


@pytest.fixture
def auth_headers(seeded_user):
    from app.core.security import create_access_token

    access_token = create_access_token(
        subject=str(seeded_user.id),
        role=seeded_user.role.value,
    )
    return {"Authorization": f"Bearer {access_token}"}
