import uuid
from pathlib import Path

from sqlalchemy import func, select

from app.models import Chunk, Document, Job


def upload(client, name="notes.txt"):
    r = client.post(
        "/api/ingest/upload", files={"file": (name, b"text " * 20, "text/plain")}
    )
    assert r.status_code == 202
    return r.json()


def test_list_is_scoped_to_the_user(auth_client, other_client):
    upload(auth_client, "mine.txt")
    upload(other_client, "theirs.txt")

    r = auth_client.get("/api/documents")

    assert r.status_code == 200
    assert [d["filename"] for d in r.json()] == ["mine.txt"]


def test_list_is_newest_first(auth_client):
    upload(auth_client, "first.txt")
    upload(auth_client, "second.txt")

    names = [d["filename"] for d in auth_client.get("/api/documents").json()]

    assert names == ["second.txt", "first.txt"]


def test_delete_removes_chunks_and_file(auth_client, db):
    body = upload(auth_client)
    doc = db.get(Document, uuid.UUID(body["document_id"]))
    db.add(
        Chunk(
            user_id=doc.user_id,
            document_id=doc.id,
            idx=0,
            content="some text",
            embedding=[0.01] * 384,
        )
    )
    db.commit()
    path = Path(doc.storage_path)
    assert path.is_file()

    assert auth_client.delete(f"/api/documents/{doc.id}").status_code == 204

    db.expunge_all()
    assert db.get(Document, doc.id) is None
    assert db.query(Chunk).count() == 0
    assert not path.exists()


def test_cannot_delete_another_users_document(auth_client, other_client, db):
    body = upload(other_client)

    r = auth_client.delete(f"/api/documents/{body['document_id']}")

    assert r.status_code == 404
    assert db.get(Document, uuid.UUID(body["document_id"])) is not None


def test_documents_are_paginated(auth_client):
    ids = {upload(auth_client, f"doc{i}.txt")["document_id"] for i in range(3)}

    first = auth_client.get("/api/documents?limit=2").json()
    second = auth_client.get("/api/documents?limit=2&offset=2").json()

    assert len(first) == 2
    assert len(second) == 1
    assert {d["id"] for d in first + second} == ids


def test_failed_document_can_be_retried(auth_client, db):
    body = upload(auth_client)
    doc = db.get(Document, uuid.UUID(body["document_id"]))
    doc.status = "failed"
    doc.error = "boom"
    db.commit()

    r = auth_client.post(f"/api/documents/{doc.id}/retry")

    assert r.status_code == 202
    db.refresh(doc)
    assert (doc.status, doc.error) == ("queued", None)
    assert (
        db.scalar(
            select(func.count(Job.id)).where(Job.document_id == doc.id)
        )
        == 2
    )


def test_retry_rejects_a_document_that_is_not_failed(auth_client, db):
    body = upload(auth_client)
    doc = db.get(Document, uuid.UUID(body["document_id"]))
    doc.status = "done"
    db.commit()

    assert auth_client.post(f"/api/documents/{doc.id}/retry").status_code == 409


def test_document_error_is_listed(auth_client, db):
    body = upload(auth_client)
    doc = db.get(Document, uuid.UUID(body["document_id"]))
    doc.status = "failed"
    doc.error = "no extractable text"
    db.commit()

    row = auth_client.get("/api/documents").json()[0]

    assert row["error"] == "no extractable text"


def test_job_status_is_scoped(auth_client, other_client):
    body = upload(auth_client)

    r = auth_client.get(f"/api/ingest/jobs/{body['job_id']}")

    assert r.status_code == 200
    assert r.json() == {"status": "queued", "error": None}
    assert other_client.get(f"/api/ingest/jobs/{body['job_id']}").status_code == 404
