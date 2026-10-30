import uuid
from types import SimpleNamespace

import pytest

from app.models import Chunk, Document, User
from app.services import retrieval


def vec(*head: float) -> list[float]:
    return [*head, *([0.0] * (384 - len(head)))]


@pytest.fixture(autouse=True)
def fake_query_embedding(monkeypatch):
    monkeypatch.setattr(retrieval, "embed_texts", lambda texts: [vec(1.0)])


@pytest.fixture
def seed(db):
    user_a = User(email="a@example.com", password_hash="x")
    user_b = User(email="b@example.com", password_hash="x")
    db.add_all([user_a, user_b])
    db.flush()

    def document(user, name):
        return Document(
            user_id=user.id,
            filename=name,
            mime="text/plain",
            size_bytes=1,
            storage_path="/tmp/none",
            status="done",
        )

    doc_a = document(user_a, "a.txt")
    doc_b = document(user_b, "b.txt")
    db.add_all([doc_a, doc_b])
    db.flush()

    def chunk(doc, idx, content, embedding):
        return Chunk(
            user_id=doc.user_id,
            document_id=doc.id,
            idx=idx,
            content=content,
            embedding=embedding,
        )

    exact = chunk(doc_a, 0, "quarterly invoice total", vec(1.0, 0.0))
    vector_only = chunk(doc_a, 1, "a page about cats", vec(0.9, 0.1))
    keyword_only = chunk(doc_a, 2, "the invoice number is 42", vec(0.0, 1.0))
    other_user = chunk(doc_b, 0, "invoice invoice invoice", vec(1.0, 0.0))
    db.add_all([exact, vector_only, keyword_only, other_user])
    db.commit()

    return SimpleNamespace(
        user_a=user_a.id,
        user_b=user_b.id,
        exact=exact.id,
        vector_only=vector_only.id,
        keyword_only=keyword_only.id,
        other_user=other_user.id,
    )


def test_fuses_vector_and_keyword_hits(db, seed):
    hits = retrieval.hybrid_search(db, seed.user_a, "invoice")
    ids = [h.id for h in hits]

    assert ids[0] == seed.exact
    assert seed.keyword_only in ids
    # Its window overlaps the top hit's, so it is merged instead of repeated.
    assert seed.vector_only not in ids


def test_hits_carry_document_metadata(db, seed):
    hit = retrieval.hybrid_search(db, seed.user_a, "invoice")[0]
    assert hit.filename == "a.txt"
    assert "quarterly invoice total" in hit.content
    assert hit.score > 0


def test_hit_context_includes_neighbouring_chunks(db, seed):
    hit = retrieval.hybrid_search(db, seed.user_a, "invoice")[0]
    assert "a page about cats" in hit.content


def test_keyword_leg_matches_any_question_term(db, seed):
    hits = retrieval.hybrid_search(db, seed.user_a, "what is the secret number for unicorns?")

    assert hits[0].id == seed.keyword_only


def test_never_returns_another_users_chunk(db, seed):
    hits = retrieval.hybrid_search(db, seed.user_a, "invoice")
    assert all(h.id != seed.other_user for h in hits)


def test_limit_is_respected(db, seed):
    assert len(retrieval.hybrid_search(db, seed.user_a, "invoice", limit=2)) == 2


def test_empty_library_returns_empty(db):
    assert retrieval.hybrid_search(db, uuid.uuid4(), "anything") == []


def test_empty_library_does_not_load_the_model(db, monkeypatch):
    calls = []
    monkeypatch.setattr(
        retrieval,
        "embed_texts",
        lambda texts: calls.append(texts) or [vec(1.0)],
    )

    assert retrieval.hybrid_search(db, uuid.uuid4(), "anything") == []
    assert calls == []

