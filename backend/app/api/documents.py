import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import get_db
from app.models import Document, Job, User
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
