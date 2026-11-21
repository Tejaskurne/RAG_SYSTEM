import pytest
from sqlalchemy import select

from app.api import chat
from app.models import Document, Job, User
from app.services import pipeline, summarize

VEC = [0.01] * 384


@pytest.fixture(autouse=True)
def fake_embeddings(monkeypatch):
    monkeypatch.setattr(pipeline, "embed_texts", lambda texts: [VEC for _ in texts])


def ingest(db, job):
    claimed = pipeline.claim_job(db)
    assert claimed is not None and claimed.id == job.id
    pipeline.process_job(job.id)


def summary_job(db):
    return db.scalar(select(Job).where(Job.kind == "summary"))


def test_ingest_stores_extractive_summary_and_queues_summary(db, make_document):
    job = make_document("notes.txt", b"the secret needle is blue. " * 20)

    ingest(db, job)

    doc = db.get(Document, job.document_id)
    db.refresh(doc)
    assert doc.summary
    assert doc.summary_status == "queued"
    queued = summary_job(db)
    assert queued is not None
    assert queued.document_id == doc.id


def test_summary_job_stores_ai_summary(db, make_document, monkeypatch):
    job = make_document("notes.txt", b"the secret needle is blue. " * 20)
    ingest(db, job)
    queued = summary_job(db)
    claimed = pipeline.claim_job(db, kind="summary", max_attempts=2)
    assert claimed.id == queued.id
    monkeypatch.setattr(summarize, "generate", lambda messages: "A short overview.")

    summarize.process_summary_job(queued.id)

    doc = db.get(Document, job.document_id)
    db.refresh(doc)
    assert doc.ai_summary == "A short overview."
    assert doc.summary_status == "done"
    db.expire_all()
    assert db.get(Job, queued.id).status == "done"


def test_summary_failure_keeps_extractive_summary(db, make_document, monkeypatch):
    job = make_document("notes.txt", b"the secret needle is blue. " * 20)
    ingest(db, job)
    queued = summary_job(db)
    extracted = db.get(Document, job.document_id).summary

    def down(messages):
        raise RuntimeError("provider down")

    monkeypatch.setattr(summarize, "generate", down)

    pipeline.claim_job(db, kind="summary", max_attempts=2)
    summarize.process_summary_job(queued.id)
    db.expire_all()
    doc = db.get(Document, job.document_id)
    assert (doc.summary_status, doc.ai_summary) == ("queued", None)

    pipeline.claim_job(db, kind="summary", max_attempts=2)
    summarize.process_summary_job(queued.id)
    db.expire_all()
    doc = db.get(Document, job.document_id)
    assert doc.summary_status == "failed"
    assert doc.summary == extracted


def test_backfill_summarizes_existing_documents(db, make_document):
    job = make_document("notes.txt", b"the secret needle is blue. " * 20)
    ingest(db, job)
    doc = db.get(Document, job.document_id)
    doc.summary = None
    doc.summary_status = "none"
    db.query(Job).filter(Job.kind == "summary").delete()
    db.commit()

    summarize.backfill_summaries(db)

    db.refresh(doc)
    assert doc.summary
    assert doc.summary_status == "queued"
    assert db.query(Job).filter(Job.kind == "summary").count() == 1

    summarize.backfill_summaries(db)
    assert db.query(Job).filter(Job.kind == "summary").count() == 1


def test_overview_question_cites_the_document(auth_client, db, monkeypatch):
    user = db.scalar(select(User).where(User.email == "a@example.com"))
    db.add(
        Document(
            user_id=user.id,
            filename="book.pdf",
            mime="application/pdf",
            size_bytes=1,
            storage_path="/tmp/book.pdf",
            status="done",
            summary="A book about wizards.",
            summary_status="done",
        )
    )
    db.commit()
    monkeypatch.setattr(chat, "generate", lambda messages: "It is about wizards [1].")

    r = auth_client.post("/api/chat", json={"message": "Summarize the document"})

    assert r.status_code == 200
    assert r.json()["sources"] == [
        {"filename": "book.pdf", "page": None, "marker": 1}
    ]


def test_fact_question_does_not_use_the_overview(auth_client, db, monkeypatch):
    user = db.scalar(select(User).where(User.email == "a@example.com"))
    db.add(
        Document(
            user_id=user.id,
            filename="book.pdf",
            mime="application/pdf",
            size_bytes=1,
            storage_path="/tmp/book.pdf",
            status="done",
            summary="A book about wizards.",
            summary_status="done",
        )
    )
    db.commit()

    def forbidden(messages):
        raise AssertionError("the model must not be called without passages")

    monkeypatch.setattr(chat, "generate", forbidden)

    r = auth_client.post("/api/chat", json={"message": "What colour is the sky?"})

    assert r.json()["answer"] == chat.NO_ANSWER
    assert r.json()["sources"] == []
