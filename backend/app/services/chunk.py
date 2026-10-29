from dataclasses import dataclass

from app.services.extract import Page


@dataclass(frozen=True)
class ChunkData:
    page: int | None
    idx: int
    content: str


def chunk_pages(
    pages: list[Page], size: int = 800, overlap: int = 150
) -> list[ChunkData]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")

    step = size - overlap
    chunks: list[ChunkData] = []
    idx = 0

    for page in pages:
        text = page.text
        start = 0
        while start < len(text):
            content = text[start : start + size]
            if content.strip():
                chunks.append(ChunkData(page=page.page, idx=idx, content=content))
                idx += 1
            if start + size >= len(text):
                break
            start += step

    return chunks
