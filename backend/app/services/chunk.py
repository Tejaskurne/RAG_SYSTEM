import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from app.services.extract import Page

SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class ChunkData:
    page: int | None
    idx: int
    content: str


def _units(text: str, size: int) -> list[str]:
    """Sentences, with any sentence longer than a chunk split at a space."""
    units: list[str] = []
    for raw in SENTENCE_BREAK.split(text):
        sentence = " ".join(raw.split())
        while len(sentence) > size:
            cut = sentence.rfind(" ", 0, size)
            cut = cut if cut > 0 else size
            units.append(sentence[:cut])
            sentence = sentence[cut:].lstrip()
        if sentence:
            units.append(sentence)
    return units


def iter_chunks(
    pages: Iterable[Page], size: int = 800, overlap: int = 160
) -> Iterator[ChunkData]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")

    idx = 0
    for page in pages:
        units = _units(page.text, size)
        start = 0
        while start < len(units):
            end = start
            length = 0
            while end < len(units):
                extra = len(units[end]) + (1 if end > start else 0)
                if length + extra > size and end > start:
                    break
                length += extra
                end += 1

            yield ChunkData(
                page=page.page,
                idx=idx,
                content=" ".join(units[start:end]),
            )
            idx += 1
            if end == len(units):
                break

            # Start the next chunk with whole trailing sentences up to `overlap`.
            back = end
            repeated = 0
            while back - 1 > start and repeated + len(units[back - 1]) <= overlap:
                back -= 1
                repeated += len(units[back]) + 1
            start = back


def chunk_pages(
    pages: list[Page], size: int = 800, overlap: int = 160
) -> list[ChunkData]:
    return list(iter_chunks(pages, size, overlap))
