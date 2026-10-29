import os
import shutil
from pathlib import Path

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://rag:rag@db:5432/rag_test"
)
STORAGE_DIR = "/tmp/rag-test-storage"

os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["STORAGE_DIR"] = STORAGE_DIR
os.environ.setdefault("JWT_SECRET", "test-secret-not-for-production")
os.environ.setdefault("OPENROUTER_API_KEY", "test-key")
os.environ.setdefault("LLM_MODEL", "openrouter/auto")

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

_url = make_url(TEST_DB_URL)
_admin_dsn = (
    f"postgresql://{_url.username}:{_url.password}@{_url.host}:{_url.port}/postgres"
)
with psycopg.connect(_admin_dsn, autocommit=True) as _conn:
    exists = _conn.execute(
        "SELECT 1 FROM pg_database WHERE datname = %s", (_url.database,)
    ).fetchone()
    if not exists:
        _conn.execute(f'CREATE DATABASE "{_url.database}"')

from app.db import SessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def prepared_db():
    init_db()
    yield


@pytest.fixture(autouse=True)
def clean_db(prepared_db):
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE users, conversations, messages, documents, chunks, jobs "
                "RESTART IDENTITY CASCADE"
            )
        )
    shutil.rmtree(STORAGE_DIR, ignore_errors=True)
    Path(STORAGE_DIR).mkdir(parents=True, exist_ok=True)
    yield


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_client(client):
    r = client.post(
        "/api/auth/signup",
        json={"email": "a@example.com", "password": "correct-horse"},
    )
    assert r.status_code == 201
    return client


@pytest.fixture
def other_client():
    with TestClient(app) as test_client:
        r = test_client.post(
            "/api/auth/signup",
            json={"email": "b@example.com", "password": "correct-horse"},
        )
        assert r.status_code == 201
        yield test_client
