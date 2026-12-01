"""Pytest fixtures for isolated DB and FastAPI TestClient."""

import os
from pathlib import Path

import pytest
from sqlalchemy import inspect
from sqlalchemy.engine import make_url

# Force isolated test DB before importing app settings/database
TEST_DB_PATH = Path(__file__).resolve().parent / "test_suite.db"
TEST_POSTGRES_URL = os.getenv("CROSSBORDER_TEST_POSTGRES_URL")
if TEST_POSTGRES_URL:
    if make_url(TEST_POSTGRES_URL).get_backend_name() != "postgresql":
        raise pytest.UsageError("CROSSBORDER_TEST_POSTGRES_URL must target a disposable, empty PostgreSQL database")
    os.environ["DATABASE_URL"] = TEST_POSTGRES_URL
else:
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()
    os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"

os.environ["APP_ENV"] = "test"
os.environ["APP_SECRET_KEY"] = "test-secret-key-for-unit-and-integration-32chars"

# The live Ollama check and socket-based probe tests talk to local services.
existing_no_proxy = os.getenv("no_proxy") or os.getenv("NO_PROXY", "")
os.environ["no_proxy"] = ",".join(filter(None, (existing_no_proxy, "localhost", "127.0.0.1")))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.database import SessionLocal, engine, init_db  # noqa: E402
from app.core.migrate import main as migrate_database  # noqa: E402
from app.main import app  # noqa: E402


def pytest_sessionstart():
    if TEST_POSTGRES_URL:
        if inspect(engine).get_table_names():
            raise pytest.UsageError("Use a disposable PostgreSQL database with an empty target schema")
        migrate_database()


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
    if not TEST_POSTGRES_URL and TEST_DB_PATH.exists():
        try:
            TEST_DB_PATH.unlink()
        except OSError:
            pass


@pytest.fixture()
def db_session():
    init_db()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
