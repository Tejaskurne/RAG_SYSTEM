import fitz
import pytest
from sqlalchemy import text

from app.models import Chunk, Document, Job
from app.services import pipeline


@pytest.fixture(autouse=True)
def fake_embeddings(monkeypatch):
    monkeypatch.setattr(
        pipeline, "embed_texts", lambda texts: [[0.01] * 384 for _ in texts]
    )


def run_job(db, job_id):
    claimed = pipeline.claim_job(db)
    assert claimed is not None and claimed.id == job_id
    pipeline.process_job(job_id)


def blank_pdf_bytes() -> bytes:
    doc = fitz.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def test_job_becomes_done_and_chunks_are_searchable(db, make_document):
    job = make_document("notes.txt", b"the secret needle is blue " * 3)

    run_job(db, job.id)

    db.expire_all()
    assert db.get(Job, job.id).status == "done"
    assert db.get(Document, job.document_id).status == "done"
    hit = db.execute(
        text(
            "SELECT 1 FROM chunks "
            "WHERE tsv @@ websearch_to_tsquery('english', 'needle')"
        )
    ).first()
    assert hit is not None


def test_chunks_carry_the_document_user_and_page(db, make_document):
    job = make_document("notes.txt", b"the secret needle is blue " * 3)

    run_job(db, job.id)

    db.expire_all()
    chunk = db.query(Chunk).one()
    doc = db.get(Document, job.document_id)
    assert chunk.user_id == doc.user_id
    assert chunk.document_id == doc.id
    assert chunk.page is None


def test_textless_pdf_fails_without_retry(db, make_document):
    job = make_document("scan.pdf", blank_pdf_bytes())

    run_job(db, job.id)

    db.expire_all()
    failed = db.get(Job, job.id)
    assert failed.status == "failed"
    assert "no extractable text" in failed.error
    document = db.get(Document, job.document_id)
    assert document.status == "failed"
    assert document.error == failed.error
    assert db.query(Chunk).count() == 0


def test_transient_error_requeues_then_fails(db, make_document, monkeypatch):
    def boom(path):
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline, "iter_pages", boom)
    job = make_document("a.txt", b"text " * 20)

    run_job(db, job.id)
    db.expire_all()
    first = db.get(Job, job.id)
    assert (first.status, first.attempts) == ("queued", 1)
    assert first.error == "boom"
    assert first.finished_at is None

    run_job(db, job.id)
    db.expire_all()
    assert db.get(Job, job.id).status == "queued"

    run_job(db, job.id)
    db.expire_all()
    failed = db.get(Job, job.id)
    assert (failed.status, failed.attempts) == ("failed", 3)
    assert db.get(Document, job.document_id).status == "failed"


def test_reprocessing_does_not_duplicate_chunks(db, make_document):
    from datetime import datetime, timedelta, timezone

    job = make_document("notes.txt", b"the secret needle is blue " * 3)
    run_job(db, job.id)
    chunks = db.query(Chunk).count()

    db.expire_all()
    row = db.get(Job, job.id)
    row.status = "running"
    row.started_at = datetime.now(timezone.utc) - timedelta(minutes=45)
    db.commit()

    assert pipeline.claim_job(db).id == job.id
    pipeline.process_job(job.id)

    db.expire_all()
    assert db.query(Chunk).count() == chunks


def test_claim_sets_running_and_returns_none_when_empty(db, make_document):
    job = make_document("a.txt", b"text " * 20)

    claimed = pipeline.claim_job(db)
    db.expire_all()
    assert claimed.id == job.id
    row = db.get(Job, job.id)
    assert row.status == "running"
    assert row.attempts == 1
    assert row.started_at is not None
    assert pipeline.claim_job(db) is None


def test_job_not_claimed_beyond_third_attempt(db, make_document):
    job = make_document("a.txt", b"text " * 20)
    db.get(Job, job.id).attempts = 3
    db.commit()

    assert pipeline.claim_job(db) is None



def test_stale_running_job_is_reclaimed(db, make_document):
    from datetime import datetime, timedelta, timezone

    job = make_document("a.txt", b"text " * 20)
    row = db.get(Job, job.id)
    row.status = "running"
    row.attempts = 1
    row.started_at = datetime.now(timezone.utc) - timedelta(minutes=45)
    db.commit()

    claimed = pipeline.claim_job(db)

    db.expire_all()
    assert claimed.id == job.id
    assert db.get(Job, job.id).attempts == 2


def test_recent_running_job_is_not_reclaimed(db, make_document):
    job = make_document("a.txt", b"text " * 20)
    row = db.get(Job, job.id)
    row.status = "running"
    row.attempts = 1
    db.commit()

    assert pipeline.claim_job(db) is None

