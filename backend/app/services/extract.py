from dataclasses import dataclass
from pathlib import Path

import fitz
from docx import Document as Docx


@dataclass(frozen=True)
class Page:
    page: int | None
    text: str


class NoTextError(Exception):
    pass


def extract(path: Path) -> list[Page]:
    ext = path.suffix.lower()
    if ext == ".pdf":
        with fitz.open(path) as doc:
            pages = [Page(i, page.get_text()) for i, page in enumerate(doc, start=1)]
    elif ext == ".docx":
        doc = Docx(str(path))
        text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        pages = [Page(None, text)]
    elif ext == ".txt":
        pages = [Page(None, path.read_text(encoding="utf-8", errors="replace"))]
    else:
        raise ValueError(f"Unsupported file type: {ext}")

    if sum(len(p.text.strip()) for p in pages) < 50:
        raise NoTextError("no extractable text")
    return pages
