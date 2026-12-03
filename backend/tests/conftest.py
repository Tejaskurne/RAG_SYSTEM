import os
import shutil
from pathlib import Path

from sqlalchemy.engine import make_url

# Reuse the configured password and host; only the database name changes.
_base_url = make_url(
    os.environ.get(
        "DATABASE_URL", "postgresql+psycopg://rag:rag@db:5432/rag"
    )
)
TEST_DB_URL = os.environ.get("TEST_DATABASE_URL") or _base_url.set(
    database="rag_test"
).render_as_string(hide_password=False)
STORAGE_DIR = "/tmp/rag-test-storage"

os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["STORAGE_DIR"] = STORAGE_DIR
os.environ.setdefault("JWT_SECRET", "test-secret-not-for-production-32chars")
os.environ.setdefault("OPENROUTER_API_KEY", "test-key")
os.environ.setdefault("LLM_MODEL", "openrouter/auto")
os.environ.setdefault("ALLOW_SIGNUP", "true")

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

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

from app.api import auth as auth_api  # noqa: E402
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
                "TRUNCATE users, conversations, messages, documents, chunks, jobs, "
                "question_usage "
                "RESTART IDENTITY CASCADE"
            )
        )
    auth_api.FAILURES.clear()
    auth_api.SIGNUPS.clear()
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
def make_document(db):
    from uuid import uuid4

    from app.models import Document, Job, User

    def _make(filename: str, data: bytes):
        user = User(email=f"u{uuid4().hex[:8]}@example.com", password_hash="x")
        db.add(user)
        db.flush()

        doc_id = uuid4()
        path = Path(STORAGE_DIR) / f"{doc_id}{Path(filename).suffix}"
        path.write_bytes(data)

        doc = Document(
            id=doc_id,
            user_id=user.id,
            filename=filename,
            mime="text/plain",
            size_bytes=len(data),
            storage_path=str(path),
            status="queued",
        )
        job = Job(user_id=user.id, document_id=doc_id, status="queued")
        db.add_all([doc, job])
        db.commit()
        return job

    return _make


@pytest.fixture
def other_client():
    with TestClient(app) as test_client:
        r = test_client.post(
            "/api/auth/signup",
            json={"email": "b@example.com", "password": "correct-horse"},
        )
        assert r.status_code == 201
        yield test_client

