from app.services.chunk import chunk_pages
from app.services.extract import Page


def test_chunks_are_bounded_and_overlap_at_sentences():
    text = " ".join(f"This is sentence number {i} with some words." for i in range(120))
    chunks = chunk_pages([Page(1, text)])

    assert len(chunks) > 1
    assert all(len(c.content) <= 800 for c in chunks)
    assert all(c.content.endswith(".") for c in chunks)
    # The next chunk repeats a whole sentence from the previous chunk.
    assert chunks[1].content.split(". ")[0] in chunks[0].content


def test_chunk_boundaries_do_not_split_words():
    chunks = chunk_pages([Page(1, "word " * 500)])

    assert len(chunks) > 1
    assert all(len(c.content) <= 800 for c in chunks)
    assert all(c.content.startswith("word") for c in chunks)
    assert all(c.content.endswith("word") for c in chunks)


def test_index_is_continuous_across_pages():
    chunks = chunk_pages([Page(1, "a " * 600), Page(2, "b " * 600)])
    assert [c.idx for c in chunks] == list(range(len(chunks)))
    assert {c.page for c in chunks} == {1, 2}


def test_whitespace_pages_are_skipped():
    assert chunk_pages([Page(1, "   ")]) == []
