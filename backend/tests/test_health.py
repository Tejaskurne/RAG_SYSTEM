def test_health_checks_db(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"db": "ok"}
