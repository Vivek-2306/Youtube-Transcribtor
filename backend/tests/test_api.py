import time

import pytest
from fastapi.testclient import TestClient

from app import youtube
from app.main import app

URL = "https://youtu.be/dQw4w9WgXcQ"
TRANSCRIPT = "\n".join(f"0:{i:02} Point number {i} <script>alert(1)</script>" for i in range(0, 60, 5))


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def notes_id(client):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(youtube, "fetch_metadata", lambda _: {"title": "Test", "channel": "Tester"})
        body = {"url": URL, "transcript": TRANSCRIPT}
        job_id = client.post("/api/notes", json=body).json()["job_id"]
        for _ in range(600):
            job = client.get(f"/api/jobs/{job_id}").json()
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.1)
    assert job["status"] == "done", job
    return job["notes_id"]


def test_invalid_link_is_rejected(client):
    response = client.post("/api/notes", json={"url": "https://example.com"})
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_url"


def test_notes_and_history(client, notes_id):
    notes = client.get(f"/api/notes/{notes_id}").json()
    assert notes["sections"] and notes["has_timestamps"]
    assert notes["sections"][0]["ai"]["diagram_mermaid"]
    assert any(n["id"] == notes_id for n in client.get("/api/notes").json())


@pytest.mark.parametrize("fmt,magic", [("md", b"# "), ("docx", b"PK"), ("pdf", b"%PDF")])
def test_exports(client, notes_id, fmt, magic):
    response = client.get(f"/api/notes/{notes_id}/export?format={fmt}")
    assert response.status_code == 200, response.text
    assert response.content.startswith(magic)
    if fmt == "md":
        assert b"<script>" not in response.content


def test_foreign_host_header_is_refused(client):
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 400
