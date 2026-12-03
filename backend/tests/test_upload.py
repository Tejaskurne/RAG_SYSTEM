from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.api import documents
from app.config import settings
from app.models import Document, Job, User


def stored_files(user_id) -> list[Path]:
    directory = Path(settings.storage_dir) / str(user_id)
    return list(directory.iterdir()) if directory.exists() else []


def upload(client, name="notes.txt", data=b"hello", mime="text/plain"):
    return client.post(
        "/api/ingest/upload", files={"file": (name, data, mime)}
    )


def chunked_upload(client, name="notes.txt", data=b"hello"):
    """An upload streamed without Content-Length, as a hostile client would send."""
    boundary = "----ragtestboundary"
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
        "Content-Type: text/plain\r\n\r\n"
    ).encode()
    body = head + data + f"\r\n--{boundary}--\r\n".encode()

    def chunks():
        for i in range(0, len(body), 64 * 1024):
            yield body[i : i + 64 * 1024]

    return client.post(
        "/api/ingest/upload",
        content=chunks(),
        headers={"content-type": f"multipart/form-data; boundary={boundary}"},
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


def test_chunked_oversize_is_stopped_before_save(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "upload_max_bytes", 1024)

    def explode(*_args, **_kwargs):
        raise AssertionError("save_upload ran on an oversized body")

    monkeypatch.setattr(documents, "save_upload", explode)

    assert chunked_upload(auth_client, data=b"x" * (2 * 1024 * 1024)).status_code == 413
    files = [p for p in Path(settings.storage_dir).rglob("*") if p.is_file()]
    assert files == []


def test_chunked_upload_under_the_limit_still_works(auth_client):
    assert chunked_upload(auth_client, data=b"hello").status_code == 202


def test_user_storage_quota_rejects_and_removes_file(
    auth_client, db, monkeypatch
):
    monkeypatch.setattr(settings, "user_storage_bytes", 10)
    user = db.scalar(select(User).where(User.email == "a@example.com"))
    assert upload(auth_client, data=b"123456").status_code == 202
    before = set(stored_files(user.id))

    r = upload(auth_client, data=b"abcdef")

    assert r.status_code == 413
    assert "storage" in r.json()["detail"].lower()
    assert set(stored_files(user.id)) == before


def test_storage_quota_is_per_user(
    auth_client, other_client, db, monkeypatch
):
    monkeypatch.setattr(settings, "user_storage_bytes", 10)
    assert upload(auth_client, data=b"123456").status_code == 202
    assert upload(other_client, data=b"123456").status_code == 202


def test_upload_without_cookie_401(client):
    assert upload(client).status_code == 401


def test_anonymous_upload_is_rejected_before_parsing(client, monkeypatch):
    def explode(*_args, **_kwargs):
        raise AssertionError("the upload endpoint ran for an anonymous request")

    monkeypatch.setattr(documents, "save_upload", explode)

    assert upload(client, data=b"x" * (2 * 1024 * 1024)).status_code == 401
    assert [p for p in Path(settings.storage_dir).rglob("*") if p.is_file()] == []


def test_forged_cookie_is_rejected_before_parsing(client, monkeypatch):
    def explode(*_args, **_kwargs):
        raise AssertionError("the upload endpoint ran for a forged cookie")

    monkeypatch.setattr(documents, "save_upload", explode)
    client.cookies.set("session", "not-a-real-jwt")

    assert upload(client, data=b"x" * (2 * 1024 * 1024)).status_code == 401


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

