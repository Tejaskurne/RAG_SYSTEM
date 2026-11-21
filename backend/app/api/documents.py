import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.auth import current_user
from app.config import settings
from app.db import get_db
from app.models import Document, Job, User
from app.schemas import DocumentOut, JobOut
from app.storage import MIME_TYPES, BadType, TooLarge, save_upload

router = APIRouter(prefix="/api", tags=["documents"])


@router.post("/ingest/upload", status_code=202)
def upload(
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

    # Serialize the sum and the insert so two uploads cannot both pass.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:uid))"),
        {"uid": str(user.id)},
    )
    used = db.scalar(
        select(func.coalesce(func.sum(Document.size_bytes), 0)).where(
            Document.user_id == user.id
        )
    )
    if used + stored.size > settings.user_storage_bytes:
        stored.path.unlink(missing_ok=True)
        raise HTTPException(status_code=413, detail="User storage limit reached")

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
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return db.scalars(
        select(Document)
        .where(Document.user_id == user.id)
        .order_by(Document.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()


@router.post("/documents/{document_id}/retry", status_code=202)
def retry_document(
    document_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    document = db.get(Document, document_id)
    if document is None or document.user_id != user.id:
        raise HTTPException(status_code=404, detail="Document not found")
    if document.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed documents can retry")

    document.status = "queued"
    document.error = None
    job = Job(
        user_id=user.id,
        document_id=document.id,
        kind="ingest",
        status="queued",
    )
    db.add(job)
    db.commit()
    return {"job_id": job.id}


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

