from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import Chunk, Document, Job
from app.services.llm import generate
from app.services.pipeline import extractive_summary

SUMMARY_MAX_ATTEMPTS = 2
SAMPLE_CHUNKS = 20
INPUT_CHARS = 16_000
BACKFILL_LOCK = 0x53554D

SUMMARY_PROMPT = (
    "Summarize the document below in 150 to 250 words of plain text. Cover its "
    "subject, purpose and main points. Do not add facts that are not in the text."
)


def _sample(db: Session, document_id: UUID) -> str:
    contents = db.scalars(
        select(Chunk.content)
        .where(Chunk.document_id == document_id)
        .order_by(Chunk.idx)
    ).all()
    if not contents:
        return ""
    if len(contents) <= SAMPLE_CHUNKS:
        picked = contents
    else:
        last = len(contents) - 1
        picked = [
            contents[round(i * last / (SAMPLE_CHUNKS - 1))]
            for i in range(SAMPLE_CHUNKS)
        ]
    return "\n\n".join(picked)[:INPUT_CHARS]


def make_summary(db: Session, document: Document) -> str:
    source = _sample(db, document.id)
    if not source:
        raise ValueError("no text to summarize")
    return generate(
        [
            {"role": "system", "content": SUMMARY_PROMPT},
            {"role": "user", "content": source},
        ]
    )


def backfill_summaries(db: Session) -> None:
    """Give documents ingested before this feature a summary and a job."""
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": BACKFILL_LOCK})
    documents = db.scalars(
        select(Document).where(
            Document.status == "done", Document.summary_status == "none"
        )
    ).all()
    for document in documents:
        document.summary = extractive_summary(db, document)
        document.summary_status = "queued"
        db.add(
            Job(
                user_id=document.user_id,
                document_id=document.id,
                kind="summary",
                status="queued",
            )
        )
    db.commit()


def process_summary_job(job_id: UUID) -> None:
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        if job is None or job.status != "running":
            return
        document = db.get(Document, job.document_id)
        if document is None:
            job.status = "failed"
            job.error = "Document not found"
            job.finished_at = datetime.now(timezone.utc)
            db.commit()
            return

        try:
            document.ai_summary = make_summary(db, document)
            document.summary_status = "done"
            job.status = "done"
            job.error = None
            job.finished_at = datetime.now(timezone.utc)
            db.commit()
        except Exception as exc:  # noqa: BLE001 - any failure is a retry decision
            db.rollback()
            job = db.get(Job, job_id)
            document = db.get(Document, job.document_id)
            failed = job.attempts >= SUMMARY_MAX_ATTEMPTS
            job.status = "failed" if failed else "queued"
            job.error = str(exc)[:500]
            job.finished_at = datetime.now(timezone.utc) if failed else None
            document.summary_status = "failed" if failed else "queued"
            db.commit()
