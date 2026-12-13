from fastapi.testclient import TestClient

from app.main import create_app

H = {"x-jobagent": "1"}


def client():
    return TestClient(create_app(start_scheduler=False, db_url="sqlite://"))


def test_local_only_protections():
    c = client()
    assert c.get("/api/status").status_code == 200
    assert c.post("/api/facts", json={"key": "a", "value": "b"}).status_code == 403  # missing header
    assert c.get("/api/status", headers={"origin": "https://evil.example"}).status_code == 403
    assert c.get("/api/status", headers={"host": "evil.example"}).status_code == 403


def test_fact_and_prefs_flow():
    c = client()
    r = c.post("/api/facts", json={"key": "contact.name", "value": "Test Person"}, headers=H)
    assert r.status_code == 200 and r.json()["status"] == "confirmed"
    assert any(f["key"] == "contact.name" for f in c.get("/api/facts").json())
    p = c.get("/api/preferences").json(); p["states"] = ["IN", "IL"]
    assert c.put("/api/preferences", json=p, headers=H).json()["states"] == ["IN", "IL"]
    assert c.get("/api/audit/verify").json()["intact"] is True


def test_delete_all_requires_approval():
    c = client()
    a = c.post("/api/data/delete-all/request", headers=H).json()
    assert c.post(f"/api/data/delete-all/{a['id']}", headers=H).status_code == 403
    c.post(f"/api/approvals/{a['id']}", json={"approve": True}, headers=H)
    assert c.post(f"/api/data/delete-all/{a['id']}", headers=H).status_code == 200
