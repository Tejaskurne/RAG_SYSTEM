import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile

from app.config import settings

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}
MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
}
BLOCK = 1024 * 1024


class BadType(Exception):
    pass


class TooLarge(Exception):
    pass


@dataclass(frozen=True)
class StoredFile:
    path: Path
    size: int
    ext: str
    filename: str


def display_name(filename: str | None) -> str:
    name = Path((filename or "").replace("\\", "/")).name
    return name[-255:]


def save_upload(
    upload: UploadFile, user_id: uuid.UUID, doc_id: uuid.UUID
) -> StoredFile:
    filename = display_name(upload.filename)
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise BadType(f"Unsupported file type: {ext or 'none'}")

    dest_dir = Path(settings.storage_dir) / str(user_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{doc_id}{ext}"

    size = 0
    try:
        with dest.open("wb") as out:
            while block := upload.file.read(BLOCK):
                size += len(block)
                if size > settings.upload_max_bytes:
                    raise TooLarge("file is too large")
                out.write(block)
    except Exception:
        dest.unlink(missing_ok=True)
        raise

    return StoredFile(path=dest, size=size, ext=ext, filename=filename)
