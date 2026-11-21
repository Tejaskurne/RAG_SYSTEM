def test_security_headers(client):
    r = client.get("/api/health")

    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"


def test_hsts_only_with_secure_cookies(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "cookie_secure", True)

    assert "strict-transport-security" in client.get("/api/health").headers
