from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.config import settings
from app.models import Document, Job, User


def upload(client, name="notes.txt", data=b"hello", mime="text/plain"):
    return client.post(
        "/api/ingest/upload", files={"file": (name, data, mime)}
    )


def test_upload_txt_creates_document_and_job(auth_client, db):
    r = upload(auth_client)
    assert r.status_code == 202

    body = r.json()
    doc = db.get(Document, UUID(body["document_id"]))
    job = db.get(Job, UUID(body["job_id"]))
    assert doc.status == "queued"
    assert job.status == "queued"
    assert doc.filename == "notes.txt"
    assert doc.size_bytes == 5
    assert Path(doc.storage_path).is_file()
    assert doc.user_id == job.user_id


def test_filename_cannot_escape_storage(auth_client, db):
    assert upload(auth_client, name="../../../evil.txt").status_code == 202
    doc = db.execute(select(Document)).scalar_one()
    storage = Path(settings.storage_dir).resolve()
    assert Path(doc.storage_path).resolve().is_relative_to(storage)
    assert doc.filename == "evil.txt"


def test_backslash_filename_is_also_reduced_to_a_name(auth_client, db):
    assert upload(auth_client, name="..\\..\\evil.txt").status_code == 202
    doc = db.execute(select(Document)).scalar_one()
    assert doc.filename == "evil.txt"


def test_wrong_extension_400(auth_client, db):
    assert upload(auth_client, name="photo.png", data=b"x", mime="image/png").status_code == 400
    assert db.execute(select(Document)).first() is None


def test_oversize_413_and_no_file(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "upload_max_bytes", 1024)
    assert upload(auth_client, data=b"x" * 2048).status_code == 413
    files = [p for p in Path(settings.storage_dir).rglob("*") if p.is_file()]
    assert files == []


def test_oversize_body_is_rejected_before_parsing(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "upload_max_bytes", 1024)
    assert upload(auth_client, data=b"x" * (2 * 1024 * 1024)).status_code == 413
    files = [p for p in Path(settings.storage_dir).rglob("*") if p.is_file()]
    assert files == []


def test_upload_without_cookie_401(client):
    assert upload(client).status_code == 401


def test_upload_belongs_to_the_logged_in_user(auth_client, db):
    upload(auth_client)
    doc = db.execute(select(Document)).scalar_one()
    user = db.execute(select(User)).scalar_one()
    assert doc.user_id == user.id


def test_long_filename_is_truncated_but_keeps_the_extension(auth_client, db):
    assert upload(auth_client, name="a" * 300 + ".txt").status_code == 202
    doc = db.execute(select(Document)).scalar_one()
    assert len(doc.filename) == 255
    assert doc.filename.endswith(".txt")

