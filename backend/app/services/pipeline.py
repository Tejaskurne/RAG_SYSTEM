from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, text
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import Chunk, Document, Job
from app.services.chunk import chunk_pages
from app.services.embed import embed_texts
from app.services.extract import NoTextError, extract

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
          AND attempts < :max_attempts
        ORDER BY created_at
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    RETURNING id
    """
)


def claim_job(db: Session) -> Job | None:
    row = db.execute(CLAIM_SQL, {"max_attempts": MAX_ATTEMPTS}).first()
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
    db.commit()


def process_job(job_id: UUID) -> None:
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        if job is None or job.status != "running":
            return
        document = db.get(Document, job.document_id)

        # A retried or re-claimed job must not add a second copy of the chunks.
        db.execute(delete(Chunk).where(Chunk.document_id == job.document_id))

        try:
            pages = extract(Path(document.storage_path))
            chunks = chunk_pages(pages)

            for start in range(0, len(chunks), INSERT_BATCH):
                batch = chunks[start : start + INSERT_BATCH]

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

            _finish(db, job, document, "done", None)
        except NoTextError as exc:
            db.rollback()
            _finish(db, job, document, "failed", str(exc))
        except Exception as exc:  # noqa: BLE001 - any failure is a retry decision
            db.rollback()
            status = "failed" if job.attempts >= MAX_ATTEMPTS else "queued"
            _finish(db, job, document, status, str(exc)[:500])
