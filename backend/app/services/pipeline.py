from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import Chunk, Document, Job
from app.services.chunk import iter_chunks
from app.services.embed import embed_texts
from app.services.extract import NoTextError, iter_pages

MAX_ATTEMPTS = 3
EMBED_BATCH = 32
INSERT_BATCH = 100
STALE_AFTER = "30 minutes"

CLAIM_SQL = text(
    """
    UPDATE jobs SET status = 'running', started_at = now(), attempts = attempts + 1
    WHERE id = (
        SELECT id FROM jobs
        WHERE (
                status = 'queued'
                OR (status = 'running' AND started_at < now() - interval '"""
    + STALE_AFTER
    + """')
              )
          AND kind = :kind
          AND attempts < :max_attempts
        ORDER BY created_at
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    RETURNING id
    """
)


def claim_job(
    db: Session, kind: str = "ingest", max_attempts: int = MAX_ATTEMPTS
) -> Job | None:
    row = db.execute(
        CLAIM_SQL, {"max_attempts": max_attempts, "kind": kind}
    ).first()
    db.commit()
    if row is None:
        return None
    db.expire_all()
    return db.get(Job, row[0])


def _finish(
    db: Session, job: Job, document: Document, status: str, error: str | None
) -> None:
    job.status = status
    job.error = error
    job.finished_at = (
        datetime.now(timezone.utc) if status in ("done", "failed") else None
    )
    document.status = status
    document.error = error
    db.commit()


def _store_batch(db: Session, document: Document, batch: list) -> None:
    vectors: list[list[float]] = []
    for offset in range(0, len(batch), EMBED_BATCH):
        part = batch[offset : offset + EMBED_BATCH]
        vectors.extend(embed_texts([c.content for c in part]))

    db.add_all(
        [
            Chunk(
                user_id=document.user_id,
                document_id=document.id,
                page=chunk.page,
                idx=chunk.idx,
                content=chunk.content,
                embedding=vector,
            )
            for chunk, vector in zip(batch, vectors, strict=True)
        ]
    )
    db.flush()


def _extractive_summary(db: Session, document: Document) -> str:
    contents = db.scalars(
        select(Chunk.content)
        .where(Chunk.document_id == document.id)
        .order_by(Chunk.idx)
    ).all()
    if not contents:
        return ""
    picked = contents[:3]
    rest = contents[3:]
    if rest:
        step = max(1, len(rest) // 7)
        picked += rest[::step][:7]
    text = " ".join(picked)
    return text[:2000].rsplit(" ", 1)[0] if len(text) > 2000 else text


def process_job(job_id: UUID) -> None:
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        if job is None or job.status != "running":
            return
        document = db.get(Document, job.document_id)
        document.status = "running"
        document.error = None
        db.commit()

        # A retried or re-claimed job must not add a second copy of the chunks.
        db.execute(delete(Chunk).where(Chunk.document_id == job.document_id))

        try:
            batch = []
            for chunk in iter_chunks(iter_pages(Path(document.storage_path))):
                batch.append(chunk)
                if len(batch) == INSERT_BATCH:
                    _store_batch(db, document, batch)
                    batch = []
            if batch:
                _store_batch(db, document, batch)

            try:
                document.summary = _extractive_summary(db, document)
                document.summary_status = "queued"
                db.add(
                    Job(
                        user_id=document.user_id,
                        document_id=document.id,
                        kind="summary",
                        status="queued",
                    )
                )
            except Exception:  # noqa: BLE001 - the summary is optional
                document.summary_status = "failed"

            _finish(db, job, document, "done", None)
        except NoTextError as exc:
            db.rollback()
            _finish(db, job, document, "failed", str(exc))
        except Exception as exc:  # noqa: BLE001 - any failure is a retry decision
            db.rollback()
            status = "failed" if job.attempts >= MAX_ATTEMPTS else "queued"
            _finish(db, job, document, status, str(exc)[:500])
