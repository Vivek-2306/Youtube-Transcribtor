import time

import pytest
from fastapi.testclient import TestClient

from app import youtube
from app.errors import AppError
from app.main import app

URL = "https://youtu.be/dQw4w9WgXcQ"
TRANSCRIPT = "\n".join(f"0:{i:02} Point number {i} <script>alert(1)</script>" for i in range(0, 60, 5))


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def wait_for(client, job_id):
    for _ in range(600):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            break
        time.sleep(0.1)
    return job


@pytest.fixture(scope="module")
def notes_id(client):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(youtube, "fetch_metadata", lambda _: {"title": "Test", "channel": "Tester"})
        body = {"url": URL, "transcript": TRANSCRIPT}
        job = wait_for(client, client.post("/api/notes", json=body).json()["job_id"])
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
    assert any(n["id"] == notes_id for n in client.get("/api/notes").json()["items"])


def make_notes(client, video_id, title, channel):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(youtube, "fetch_metadata", lambda _: {"title": title, "channel": channel})
        body = {"url": f"https://youtu.be/{video_id}", "transcript": TRANSCRIPT}
        job = wait_for(client, client.post("/api/notes", json=body).json()["job_id"])
    assert job["status"] == "done", job
    return job["notes_id"]


def test_search_and_pagination(client, notes_id):
    rust = make_notes(client, "aaaaaaaaaaa", "Learning Rust 100% fast", "Ferris Academy")
    make_notes(client, "bbbbbbbbbbb", "Cooking pasta", "Ferris Academy")

    def listing(**params):
        return client.get("/api/notes", params=params).json()

    assert [n["id"] for n in listing(q="rust")["items"]] == [rust]
    assert listing(q="ferris")["total"] == 2
    assert listing(q="ferris rust")["total"] == 1  # every word must match
    assert listing(q="100%")["total"] == 1  # % is literal, not a wildcard
    assert listing(q="%")["total"] == 1
    assert listing(q="_")["total"] == 0
    assert listing(q="nothing like this")["items"] == []

    everything = listing()
    assert everything["total"] >= 3
    first = listing(limit=1, offset=0)
    second = listing(limit=1, offset=1)
    assert first["total"] == everything["total"]
    assert first["items"][0]["id"] == everything["items"][0]["id"]
    assert second["items"][0]["id"] == everything["items"][1]["id"]
    assert client.get("/api/notes", params={"limit": 0}).status_code == 422


def test_failed_job_can_be_retried(client):
    calls = []

    def fetch(video_id):
        calls.append(video_id)
        if len(calls) == 1:
            raise AppError("transcript_failed")
        segments = [{"start": float(i * 5), "duration": 5.0, "text": f"Point {i}"} for i in range(12)]
        return youtube.FetchedTranscript(segments, "en", False)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(youtube, "fetch_metadata", lambda _: {"title": "Flaky", "channel": "Tester"})
        patch.setattr(youtube, "fetch_transcript", fetch)
        body = {"url": "https://youtu.be/ccccccccccc"}
        job_id = client.post("/api/notes", json=body).json()["job_id"]
        job = wait_for(client, job_id)
        assert job["status"] == "failed" and job["retryable"]
        assert job["error_code"] == "transcript_failed"

        assert client.post(f"/api/jobs/{job_id}/retry").status_code == 202
        job = wait_for(client, job_id)
    assert job["status"] == "done", job
    assert job["error_code"] is None and not job["retryable"]
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 409  # only failed jobs
    assert client.post("/api/jobs/nope/retry").status_code == 404


def no_captions(video_id):
    raise AppError("no_captions")


def test_errors_that_need_user_action_are_not_retryable(client):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(youtube, "fetch_metadata", lambda _: {"title": "Quiet", "channel": "Tester"})
        patch.setattr(youtube, "fetch_transcript", no_captions)
        job_id = client.post("/api/notes", json={"url": "https://youtu.be/ddddddddddd"}).json()["job_id"]
        job = wait_for(client, job_id)
    assert (job["error_code"], job["retryable"]) == ("no_captions", False)
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 409


@pytest.mark.parametrize("fmt,magic", [("md", b"# "), ("docx", b"PK"), ("pdf", b"%PDF")])
def test_exports(client, notes_id, fmt, magic):
    response = client.get(f"/api/notes/{notes_id}/export?format={fmt}")
    assert response.status_code == 200, response.text
    assert response.content.startswith(magic)
    if fmt == "md":
        assert b"<script>" not in response.content


def test_foreign_host_header_is_refused(client):
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 400
