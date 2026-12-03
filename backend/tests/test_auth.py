from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import func, select

from app.api import auth as auth_api
from app.api.auth import _client_host
from app.config import settings
from app.models import User


def signup(client, email="a@example.com", password="correct-horse"):
    return client.post(
        "/api/auth/signup", json={"email": email, "password": password}
    )


def request_from(peer, forwarded=None):
    headers = {"x-forwarded-for": forwarded} if forwarded else {}
    return SimpleNamespace(
        client=SimpleNamespace(host=peer),
        headers=headers,
    )


def test_signup_closes_once_an_account_exists(client, monkeypatch):
    monkeypatch.setattr(settings, "allow_signup", False)

    assert signup(client, "a@example.com").status_code == 201
    assert signup(client, "b@example.com").status_code == 403


def test_signup_stops_at_the_configured_user_limit(client, db):
    for i in range(settings.max_users - 1):
        db.add(User(email=f"u{i}@example.com", password_hash="x"))
    db.commit()

    assert signup(client, "twentieth@example.com").status_code == 201
    assert signup(client, "twenty-first@example.com").status_code == 403


def test_forwarded_for_is_only_read_from_a_trusted_proxy(monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxies", "127.0.0.1,10.0.0.0/8")

    assert (
        _client_host(request_from("127.0.0.1", "203.0.113.5, 10.0.0.2"))
        == "203.0.113.5"
    )
    assert _client_host(request_from("198.51.100.7", "203.0.113.5")) == "198.51.100.7"


def test_large_json_body_is_rejected(client):
    r = client.post(
        "/api/auth/login",
        content=b"x" * (2 * 1024 * 1024),
        headers={"content-type": "application/json"},
    )

    assert r.status_code == 413


def test_signup_sets_cookie_and_stores_hash(client, db):
    r = signup(client, email="A@Example.com")
    assert r.status_code == 201
    assert "session" in r.cookies
    assert "httponly" in r.headers["set-cookie"].lower()
    assert "samesite=lax" in r.headers["set-cookie"].lower()

    row = db.execute(select(User)).scalar_one()
    assert row.email == "a@example.com"
    assert row.password_hash != "correct-horse"
    assert row.password_hash.startswith("$argon2id$")


def test_duplicate_email_409(client):
    assert signup(client).status_code == 201
    assert signup(client).status_code == 409


def test_wrong_password_401(client):
    signup(client)
    client.post("/api/auth/logout")
    r = client.post(
        "/api/auth/login", json={"email": "a@example.com", "password": "wrong-password"}
    )
    assert r.status_code == 401


def test_login_with_right_password_200(client):
    signup(client)
    client.post("/api/auth/logout")
    r = client.post(
        "/api/auth/login",
        json={"email": "A@EXAMPLE.COM", "password": "correct-horse"},
    )
    assert r.status_code == 200
    assert r.json()["email"] == "a@example.com"
    assert "session" in r.cookies


def test_short_password_422(client):
    assert signup(client, password="short").status_code == 422


def test_me_without_cookie_401(client):
    assert client.get("/api/auth/me").status_code == 401


def test_tampered_cookie_401(client):
    client.cookies.set("session", "not-a-real-token")
    assert client.get("/api/auth/me").status_code == 401


def test_logout_clears_cookie(client):
    signup(client)
    assert client.get("/api/auth/me").status_code == 200
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401


def test_too_many_failed_logins_are_blocked(client):
    signup(client)
    client.post("/api/auth/logout")
    for _ in range(5):
        r = client.post(
            "/api/auth/login",
            json={"email": "a@example.com", "password": "wrong-password"},
        )
        assert r.status_code == 401

    r = client.post(
        "/api/auth/login",
        json={"email": "a@example.com", "password": "correct-horse"},
    )
    assert r.status_code == 429


def test_many_failures_from_one_ip_are_blocked(client, monkeypatch):
    monkeypatch.setattr(auth_api, "MAX_IP_FAILURES", 3)
    signup(client)
    client.post("/api/auth/logout")

    for i in range(3):
        client.post(
            "/api/auth/login",
            json={"email": f"nobody{i}@example.com", "password": "wrong-password"},
        )

    r = client.post(
        "/api/auth/login",
        json={"email": "a@example.com", "password": "correct-horse"},
    )
    assert r.status_code == 429


def test_signup_is_throttled_per_ip(client, monkeypatch):
    monkeypatch.setattr(settings, "signup_ip_limit", 1)

    assert signup(client, "a@example.com").status_code == 201
    assert signup(client, "b@example.com").status_code == 429


def test_logout_revokes_an_existing_token(client):
    signup(client)
    token = client.cookies.get("session")
    client.post("/api/auth/logout")

    client.cookies.set("session", token)

    assert client.get("/api/auth/me").status_code == 401


def test_delete_account_removes_the_user_and_files(client, db):
    signup(client)
    assert (
        client.post(
            "/api/ingest/upload",
            files={"file": ("notes.txt", b"hello world " * 10, "text/plain")},
        ).status_code
        == 202
    )
    user_id = db.scalar(select(User.id))
    directory = Path(settings.storage_dir) / str(user_id)
    assert directory.exists()

    r = client.request(
        "DELETE", "/api/auth/me", json={"password": "correct-horse"}
    )

    assert r.status_code == 204
    db.expire_all()
    assert db.scalar(select(func.count(User.id))) == 0
    assert not directory.exists()
    assert client.get("/api/auth/me").status_code == 401


def test_delete_account_needs_the_password(client):
    signup(client)

    r = client.request("DELETE", "/api/auth/me", json={"password": "wrong-pass"})

    assert r.status_code == 401


def test_successful_login_clears_failures(client):
    signup(client)
    client.post("/api/auth/logout")
    for _ in range(4):
        client.post(
            "/api/auth/login",
            json={"email": "a@example.com", "password": "wrong-password"},
        )
    assert client.post(
        "/api/auth/login",
        json={"email": "a@example.com", "password": "correct-horse"},
    ).status_code == 200

    assert client.post(
        "/api/auth/login",
        json={"email": "a@example.com", "password": "wrong-password"},
    ).status_code == 401

