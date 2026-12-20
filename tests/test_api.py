from fastapi.testclient import TestClient

from app.main import app


def test_health_and_empty_jobs():
    with TestClient(app) as client:
        assert client.get("/api/health").json()["ok"] is True
        assert client.get("/api/jobs").json() == []
        assert client.get("/api/jobs/nope").status_code == 404


def test_bad_link_fails_cleanly():
    import time
    with TestClient(app) as client:
        job = client.post("/api/jobs", json={"url": "hello no link here"}).json()
        for _ in range(50):
            state = client.get(f"/api/jobs/{job['id']}").json()
            if state["status"] in ("failed", "done"):
                break
            time.sleep(0.1)
        assert state["status"] == "failed"
        assert "No supported link" in state["error"]