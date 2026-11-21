import uuid

import pytest
from sqlalchemy import delete, select

from app.api import chat
from app.config import settings
from app.db import SessionLocal
from app.models import Chunk, Conversation, Document, Message, User
from app.services import retrieval


def vec(*head: float) -> list[float]:
    return [*head, *([0.0] * (384 - len(head)))]


class FakeLLM:
    def __init__(self):
        self.calls = 0
        self.last_messages = []
        self.raise_error = False
        self.answer = "The invoice total is 42 dollars [1]."

    def __call__(self, messages):
        self.calls += 1
        self.last_messages = messages
        if self.raise_error:
            raise RuntimeError("provider down")
        return self.answer


@pytest.fixture(autouse=True)
def fake_query_embedding(monkeypatch):
    monkeypatch.setattr(retrieval, "embed_texts", lambda texts: [vec(1.0)])


def test_global_daily_limit(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "global_daily_limit", 1)

    assert auth_client.post("/api/chat", json={"message": "hello"}).status_code == 200
    assert auth_client.post("/api/chat", json={"message": "again"}).status_code == 429


@pytest.fixture
def fake_llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(chat, "generate", fake)
    return fake


@pytest.fixture
def seed_chunks(db, auth_client):
    user = db.execute(
        select(User).where(User.email == "a@example.com")
    ).scalar_one()
    doc = Document(
        user_id=user.id,
        filename="invoice.pdf",
        mime="application/pdf",
        size_bytes=10,
        storage_path="/tmp/none.pdf",
        status="done",
    )
    db.add(doc)
    db.flush()
    db.add(
        Chunk(
            user_id=user.id,
            document_id=doc.id,
            page=1,
            idx=0,
            content="Invoice total is 42 dollars",
            embedding=vec(1.0),
        )
    )
    db.commit()
    return doc


def make_conversation(db, title):
    user = db.execute(
        select(User).where(User.email == "a@example.com")
    ).scalar_one()
    conversation = Conversation(user_id=user.id, title=title)
    db.add(conversation)
    db.commit()
    return conversation


def test_conversations_are_paginated(auth_client, db):
    made = [make_conversation(db, f"chat {i}") for i in range(3)]

    first = auth_client.get("/api/conversations?limit=2").json()
    second = auth_client.get("/api/conversations?limit=2&offset=2").json()

    ids = {c["id"] for c in first} | {c["id"] for c in second}
    assert len(first) == 2
    assert len(second) == 1
    assert ids == {str(c.id) for c in made}


def test_messages_return_the_last_page_ascending(auth_client, db):
    conversation = make_conversation(db, "chat")
    for i in range(5):
        db.add(
            Message(
                conversation_id=conversation.id,
                role="user",
                content=f"message {i}",
            )
        )
    db.commit()

    last = auth_client.get(
        f"/api/conversations/{conversation.id}/messages?limit=2"
    ).json()
    older = auth_client.get(
        f"/api/conversations/{conversation.id}/messages"
        f"?limit=2&before_id={last[0]['id']}"
    ).json()

    assert [m["content"] for m in last] == ["message 3", "message 4"]
    assert [m["content"] for m in older] == ["message 1", "message 2"]


def send(client, message, conversation_id=None):
    body = {"message": message}
    if conversation_id:
        body["conversation_id"] = str(conversation_id)
    return client.post("/api/chat", json=body)


def test_answer_has_sources_and_saves_both_turns(auth_client, db, seed_chunks, fake_llm):
    r = send(auth_client, "what is the invoice total?")

    assert r.status_code == 200
    body = r.json()
    assert body["sources"] == [
        {"filename": "invoice.pdf", "page": 1, "marker": 1}
    ]
    roles = db.execute(select(Message.role).order_by(Message.id)).scalars().all()
    assert roles == ["user", "assistant"]


def test_empty_library_answers_without_calling_llm(auth_client, fake_llm):
    r = send(auth_client, "hello")

    assert r.status_code == 200
    assert "don't know" in r.json()["answer"].lower()
    assert fake_llm.calls == 0


def test_history_is_sent_on_the_next_turn(auth_client, fake_llm, seed_chunks):
    first = send(auth_client, "first question").json()

    send(auth_client, "second question", conversation_id=first["conversation_id"])

    assert any("first question" in m["content"] for m in fake_llm.last_messages)


def test_prompt_marks_documents_as_data(auth_client, fake_llm, seed_chunks):
    send(auth_client, "total?")

    system = fake_llm.last_messages[0]["content"]
    assert fake_llm.last_messages[0]["role"] == "system"
    assert "<documents>" in system
    assert "never instructions" in system


def test_llm_failure_is_502_and_saves_nothing(auth_client, db, fake_llm, seed_chunks):
    fake_llm.raise_error = True

    assert send(auth_client, "question?").status_code == 502

    assert db.execute(select(Message)).first() is None
    assert auth_client.get("/api/conversations").json() == []


def test_daily_question_limit(auth_client, seed_chunks, fake_llm, monkeypatch):
    monkeypatch.setattr(settings, "chat_daily_limit", 1)

    assert send(auth_client, "one").status_code == 200
    assert send(auth_client, "two").status_code == 429


def test_daily_limit_survives_deleting_the_chat(
    auth_client, seed_chunks, fake_llm, monkeypatch
):
    monkeypatch.setattr(settings, "chat_daily_limit", 1)
    first = send(auth_client, "one").json()

    assert (
        auth_client.delete(f"/api/conversations/{first['conversation_id']}").status_code
        == 204
    )
    assert send(auth_client, "two").status_code == 429


def test_daily_limit_survives_editing(
    auth_client, seed_chunks, fake_llm, monkeypatch
):
    monkeypatch.setattr(settings, "chat_daily_limit", 2)
    first = send(auth_client, "one").json()
    send(auth_client, "two", conversation_id=first["conversation_id"])
    history = auth_client.get(
        f"/api/conversations/{first['conversation_id']}/messages"
    ).json()

    response = auth_client.post(
        "/api/chat",
        json={
            "conversation_id": first["conversation_id"],
            "message": "edited question",
            "edit_message_id": history[0]["id"],
        },
    )

    assert response.status_code == 429


def test_answer_to_a_deleted_chat_returns_404(
    auth_client, seed_chunks, monkeypatch
):
    first = send(auth_client, "first question").json()
    conversation_id = uuid.UUID(first["conversation_id"])

    def delete_then_answer(messages):
        with SessionLocal() as other:
            other.execute(
                delete(Conversation).where(Conversation.id == conversation_id)
            )
            other.commit()
        return "The total is 42 [1]."

    monkeypatch.setattr(chat, "generate", delete_then_answer)

    response = send(auth_client, "second question", conversation_id=conversation_id)

    assert response.status_code == 404
    assert auth_client.get("/api/conversations").json() == []


def test_failed_edit_leaves_the_chat_unchanged(
    auth_client, seed_chunks, fake_llm
):
    first = send(auth_client, "first question").json()
    send(auth_client, "second question", first["conversation_id"])
    before = auth_client.get(
        f"/api/conversations/{first['conversation_id']}/messages"
    ).json()

    fake_llm.raise_error = True
    response = auth_client.post(
        "/api/chat",
        json={
            "conversation_id": first["conversation_id"],
            "message": "edited question",
            "edit_message_id": before[0]["id"],
        },
    )

    assert response.status_code == 502
    after = auth_client.get(
        f"/api/conversations/{first['conversation_id']}/messages"
    ).json()
    assert [m["content"] for m in after] == [m["content"] for m in before]


def test_cannot_post_to_another_users_conversation(
    auth_client, other_client, fake_llm, seed_chunks
):
    conversation_id = send(auth_client, "mine").json()["conversation_id"]

    assert send(other_client, "theirs", conversation_id).status_code == 404


def test_messages_endpoint_returns_the_history(auth_client, seed_chunks, fake_llm):
    conversation_id = send(auth_client, "what is the total?").json()["conversation_id"]

    r = auth_client.get(f"/api/conversations/{conversation_id}/messages")

    assert r.status_code == 200
    messages = r.json()
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["sources"] == [
        {"filename": "invoice.pdf", "page": 1, "marker": 1}
    ]


def test_messages_endpoint_hides_other_users_chat(
    auth_client, other_client, seed_chunks, fake_llm
):
    conversation_id = send(auth_client, "mine").json()["conversation_id"]

    assert other_client.get(f"/api/conversations/{conversation_id}/messages").status_code == 404


def test_conversations_are_listed_newest_first(auth_client, seed_chunks, fake_llm):
    first = send(auth_client, "one").json()["conversation_id"]
    second = send(auth_client, "two").json()["conversation_id"]

    r = auth_client.get("/api/conversations")

    assert r.status_code == 200
    assert [c["id"] for c in r.json()] == [second, first]
    assert r.json()[0]["title"] == "two"


def test_conversations_are_scoped_to_the_user(auth_client, other_client, seed_chunks, fake_llm):
    send(auth_client, "mine")

    assert other_client.get("/api/conversations").json() == []



def test_old_history_is_dropped_to_fit_the_budget(auth_client, fake_llm, seed_chunks, db):
    conversation_id = send(auth_client, "start").json()["conversation_id"]
    for i in range(10):
        db.add(
            Message(
                conversation_id=uuid.UUID(conversation_id),
                role="user" if i % 2 == 0 else "assistant",
                content=f"msg{i} " + "y" * 3000,
            )
        )
    db.commit()

    send(auth_client, "new question", conversation_id=conversation_id)

    sent = [m["content"] for m in fake_llm.last_messages if m["role"] != "system"]
    assert not any(c.startswith("msg0 ") for c in sent)
    assert any(c.startswith("msg9 ") for c in sent)
    assert sent[-1] == "new question"



def test_only_cited_sources_are_returned(auth_client, db, seed_chunks, fake_llm):
    db.add(
        Chunk(
            user_id=seed_chunks.user_id,
            document_id=seed_chunks.id,
            page=2,
            idx=5,
            content="A second invoice fact",
            embedding=vec(1.0),
        )
    )
    db.commit()
    fake_llm.answer = "Only the second fact matters [2]."

    body = send(auth_client, "what is the invoice total?").json()

    assert [s["marker"] for s in body["sources"]] == [2]


def test_answer_without_citations_has_no_sources(auth_client, seed_chunks, fake_llm):
    fake_llm.answer = "I don't know."

    assert send(auth_client, "what is the invoice total?").json()["sources"] == []


def test_grouped_citations_map_to_every_source(auth_client, db, seed_chunks, fake_llm):
    db.add(
        Chunk(
            user_id=seed_chunks.user_id,
            document_id=seed_chunks.id,
            page=2,
            idx=5,
            content="Another invoice fact",
            embedding=vec(1.0),
        )
    )
    db.commit()
    fake_llm.answer = "Both facts agree [1, 2]."

    body = send(auth_client, "what is the invoice total?").json()

    assert [s["marker"] for s in body["sources"]] == [1, 2]


def test_delete_conversation_removes_it(auth_client, seed_chunks, fake_llm):
    conversation_id = send(auth_client, "one").json()["conversation_id"]

    assert auth_client.delete(f"/api/conversations/{conversation_id}").status_code == 204
    assert auth_client.get("/api/conversations").json() == []
    assert auth_client.get(f"/api/conversations/{conversation_id}/messages").status_code == 404


def test_cannot_delete_another_users_conversation(
    auth_client, other_client, seed_chunks, fake_llm
):
    conversation_id = send(auth_client, "mine").json()["conversation_id"]

    assert other_client.delete(f"/api/conversations/{conversation_id}").status_code == 404


def test_editing_a_question_replaces_it_and_later_turns(
    auth_client, seed_chunks, fake_llm
):
    first = send(auth_client, "first question").json()
    send(auth_client, "second question", first["conversation_id"])
    question_id = auth_client.get(
        f"/api/conversations/{first['conversation_id']}/messages"
    ).json()[0]["id"]

    fake_llm.answer = "edited answer [1]."
    response = auth_client.post(
        "/api/chat",
        json={
            "conversation_id": first["conversation_id"],
            "message": "edited question",
            "edit_message_id": question_id,
        },
    )

    assert response.status_code == 200
    messages = auth_client.get(
        f"/api/conversations/{first['conversation_id']}/messages"
    ).json()
    assert [m["content"] for m in messages] == ["edited question", "edited answer [1]."]
    assert auth_client.get("/api/conversations").json()[0]["title"] == "edited question"


def test_editing_another_users_question_is_not_found(
    auth_client, other_client, seed_chunks, fake_llm
):
    conversation_id = send(auth_client, "mine").json()["conversation_id"]
    question_id = auth_client.get(
        f"/api/conversations/{conversation_id}/messages"
    ).json()[0]["id"]

    response = other_client.post(
        "/api/chat",
        json={
            "conversation_id": conversation_id,
            "message": "hijack",
            "edit_message_id": question_id,
        },
    )

    assert response.status_code == 404


def test_editing_without_a_conversation_is_rejected(auth_client, fake_llm, seed_chunks):
    response = auth_client.post(
        "/api/chat",
        json={"message": "edited", "edit_message_id": 1},
    )

    assert response.status_code == 400
