from app.services.chunk import chunk_pages
from app.services.extract import Page


def test_chunks_are_bounded_and_overlap():
    chunks = chunk_pages([Page(1, "word " * 500)])
    assert len(chunks) > 1
    assert all(len(c.content) <= 800 for c in chunks)
    assert chunks[1].content[:150] == chunks[0].content[-150:]


def test_index_is_continuous_across_pages():
    chunks = chunk_pages([Page(1, "a " * 600), Page(2, "b " * 600)])
    assert [c.idx for c in chunks] == list(range(len(chunks)))
    assert {c.page for c in chunks} == {1, 2}


def test_whitespace_pages_are_skipped():
    assert chunk_pages([Page(1, "   ")]) == []
