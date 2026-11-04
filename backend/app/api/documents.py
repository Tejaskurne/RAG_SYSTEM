import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import current_user
from app.config import settings
from app.db import get_db
from app.models import Document, Job, User
from app.schemas import DocumentOut, JobOut
from app.storage import MIME_TYPES, BadType, TooLarge, save_upload

router = APIRouter(prefix="/api", tags=["documents"])


# shortcut: only Content-Length is checked; a chunked upload still spools until
# save_upload rejects it, so put a body-size limit on the proxy when you add one.
def reject_oversize(request: Request) -> None:
    """Stop huge bodies before Starlette spools them to disk."""
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > settings.upload_max_bytes + 1024 * 1024:
        raise HTTPException(status_code=413, detail="File is too large")


@router.post("/ingest/upload", status_code=202)
def upload(
    _size: None = Depends(reject_oversize),
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    doc_id = uuid.uuid4()
    try:
        stored = save_upload(file, user.id, doc_id)
    except BadType as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except TooLarge:
        raise HTTPException(status_code=413, detail="File is too large") from None

    document = Document(
        id=doc_id,
        user_id=user.id,
        filename=stored.filename,
        mime=MIME_TYPES[stored.ext],
        size_bytes=stored.size,
        storage_path=str(stored.path),
        status="queued",
    )
    job = Job(user_id=user.id, document_id=doc_id, status="queued")

    db.add_all([document, job])
    try:
        db.commit()
    except Exception:
        db.rollback()
        stored.path.unlink(missing_ok=True)
        raise

    return {"job_id": job.id, "document_id": document.id}


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return db.scalars(
        select(Document)
        .where(Document.user_id == user.id)
        .order_by(Document.created_at.desc())
    ).all()


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(
    document_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    document = db.get(Document, document_id)
    if document is None or document.user_id != user.id:
        raise HTTPException(status_code=404, detail="Document not found")

    path = Path(document.storage_path)
    db.delete(document)
    db.commit()
    path.unlink(missing_ok=True)


@router.get("/ingest/jobs/{job_id}", response_model=JobOut)
def job_status(
    job_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    job = db.get(Job, job_id)
    if job is None or job.user_id != user.id:
        raise HTTPException(status_code=404, detail="Job not found")
    return job

