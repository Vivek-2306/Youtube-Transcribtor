import time

import pytest
from fastapi.testclient import TestClient

from app import playlist, ratelimit, youtube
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


def test_ask_answers_from_the_stored_transcript(client, notes_id):
    body = {"question": "What is point 5?", "history": [{"question": "Hi", "answer": "Hello"}]}
    response = client.post(f"/api/notes/{notes_id}/ask", json=body)
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["covered"] and answer["from_video"]
    assert all(isinstance(t, int) for t in answer["citations"])


def test_ask_works_for_notes_without_a_linked_transcript(client, notes_id):
    from app.db import Notes, session_scope

    with session_scope() as db:
        db.get(Notes, notes_id).transcript_id = None  # like notes made before the link existed
    assert client.post(f"/api/notes/{notes_id}/ask", json={"question": "Why?"}).status_code == 200


def test_ask_rejects_bad_requests(client, notes_id):
    assert client.post("/api/notes/nope/ask", json={"question": "Why?"}).status_code == 404
    assert client.post(f"/api/notes/{notes_id}/ask", json={"question": ""}).status_code == 422
    assert client.post(f"/api/notes/{notes_id}/ask", json={"question": "x" * 501}).status_code == 422
    too_many = [{"question": "q", "answer": "a"}] * 7
    assert (
        client.post(
            f"/api/notes/{notes_id}/ask", json={"question": "q", "history": too_many}
        ).status_code
        == 422
    )


def test_ask_counts_against_the_rate_limit(client, notes_id):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ratelimit, "allow", lambda ip: False)
        assert client.post(f"/api/notes/{notes_id}/ask", json={"question": "Why?"}).status_code == 429


def fake_playlist(patch, ids, title="Course <b>1</b>"):
    videos = [{"id": i, "title": f"Video {i}"} for i in ids]
    patch.setattr(playlist, "resolve", lambda pid: playlist.Playlist(title, videos, False))
    patch.setattr(youtube, "fetch_metadata", lambda i: {"title": f"Video {i}", "channel": "Tester"})

    def fetch(video_id):
        segments = [
            {"start": float(t * 5), "duration": 5.0, "text": f"{video_id} line {t}"} for t in range(12)
        ]
        return youtube.FetchedTranscript(segments, "en", False)

    patch.setattr(youtube, "fetch_transcript", fetch)


def wait_for_batch(client, batch_id):
    for _ in range(600):
        batch = client.get(f"/api/batches/{batch_id}").json()
        if batch["finished"]:
            break
        time.sleep(0.1)
    return batch


PLAYLIST_URL = "https://www.youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"


def test_playlist_batch_runs_every_video_and_exports_one_file(client):
    ids = ["eeeeeeeeeee", "fffffffffff", "ggggggggggg"]
    with pytest.MonkeyPatch.context() as patch:
        fake_playlist(patch, ids)
        response = client.post("/api/playlists", json={"url": PLAYLIST_URL})
        assert response.status_code == 202, response.text
        batch = wait_for_batch(client, response.json()["batch_id"])
    assert [i["status"] for i in batch["items"]] == ["done"] * 3
    assert [i["youtube_id"] for i in batch["items"]] == ids
    assert all(i["notes_id"] for i in batch["items"])

    export = client.get(f"/api/batches/{batch['id']}/export")
    assert export.status_code == 200
    assert export.headers["content-disposition"].endswith('.md"')
    text = export.text
    assert text.count("\n---\n") == 3 and "<b>" not in text  # playlist title is escaped
    assert text.startswith("# Course &lt;b>1&lt;/b>")

    # The same playlist again is served from the notes already made: no new generation requests.
    with pytest.MonkeyPatch.context() as patch:
        fake_playlist(patch, ids)
        patch.setattr(ratelimit, "allow", lambda ip: pytest.fail("cached videos must not use the limit"))
        again = client.post("/api/playlists", json={"url": PLAYLIST_URL}).json()["batch_id"]
    assert [i["status"] for i in client.get(f"/api/batches/{again}").json()["items"]] == ["done"] * 3


def test_playlist_stops_queueing_when_the_hourly_limit_is_reached(client):
    allowed = iter([True, False, False])
    with pytest.MonkeyPatch.context() as patch:
        fake_playlist(patch, ["hhhhhhhhhhh", "iiiiiiiiiii", "jjjjjjjjjjj"])
        patch.setattr(ratelimit, "allow", lambda ip: next(allowed))
        batch_id = client.post("/api/playlists", json={"url": PLAYLIST_URL}).json()["batch_id"]
        batch = wait_for_batch(client, batch_id)
    assert [i["status"] for i in batch["items"]] == ["done", "skipped", "skipped"]
    assert "limit" in batch["items"][1]["error"] and batch["items"][1]["job_id"] is None
    assert client.get(f"/api/batches/{batch_id}/export").status_code == 200


def test_playlist_errors(client):
    for url, code in [
        ("https://example.com", "invalid_playlist"),
        (PLAYLIST_URL.replace("PLF", "RDF"), "playlist_mix"),
    ]:
        response = client.post("/api/playlists", json={"url": url})
        assert (response.status_code, response.json()["code"]) == (400, code)
    assert client.get("/api/batches/nope").status_code == 404
    assert client.get("/api/batches/nope/export").status_code == 404


def test_batch_export_with_nothing_ready_is_refused(client):
    from app.db import Batch, session_scope

    with session_scope() as db:
        batch = Batch(playlist_id="x" * 12, title="Empty", items=[], truncated=False)
        db.add(batch)
        db.flush()
        batch_id = batch.id
    assert client.get(f"/api/batches/{batch_id}/export").status_code == 409


def edit_body(notes, **changes):
    body = {k: notes[k] for k in ("title", "summary", "sections", "key_takeaways")}
    return body | changes


def test_notes_api_includes_snippet_fields_and_edited_flag(client, notes_id):
    notes = client.get(f"/api/notes/{notes_id}").json()
    assert notes["edited"] is False
    ai = notes["sections"][0]["ai"]
    assert {"code_snippet", "code_language", "math_example"} <= ai.keys()
    assert any(s["ai"]["code_snippet"] for s in notes["sections"])  # the demo model writes one
    assert any(s["ai"]["math_example"] for s in notes["sections"])


def test_editing_notes_saves_cleans_and_flags(client):
    notes_id = make_notes(client, "kkkkkkkkkkk", "Editable", "Tester")
    notes = client.get(f"/api/notes/{notes_id}").json()
    first, second = notes["sections"][0], notes["sections"][1]
    first["heading"] = "  A new   heading "
    first["points"] = ["kept", "  ", "<script>alert(1)</script>"]
    first["ai"] |= {
        "code_snippet": "```js\nlet a = 1  \n```",
        "code_language": "JS",
        "diagram_mermaid": None,
    }
    body = edit_body(notes, title="  Edited title ", sections=[first, second], key_takeaways=["one", ""])
    response = client.put(f"/api/notes/{notes_id}", json=body)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["title"] == "Edited title" and saved["edited"] is True
    assert [s["heading"] for s in saved["sections"]][0] == "A new heading"
    assert saved["sections"][0]["points"] == ["kept", "<script>alert(1)</script>"]
    assert saved["sections"][0]["ai"]["code_snippet"] == "let a = 1"  # fence and trailing space removed
    assert saved["sections"][0]["ai"]["code_language"] == "js"
    assert saved["key_takeaways"] == ["one"]
    assert saved["has_timestamps"] == notes["has_timestamps"]  # source details are kept
    assert len(saved["sections"]) == 2  # the third section was removed

    # The next read and every export use the edited text, still escaped.
    assert client.get(f"/api/notes/{notes_id}").json()["title"] == "Edited title"
    markdown = client.get(f"/api/notes/{notes_id}/export?format=md").text
    assert "# Edited title" in markdown and "<script>" not in markdown
    assert "let a = 1" in markdown


@pytest.mark.parametrize(
    "change",
    [
        {"title": "  "},
        {"sections": []},
        {"key_takeaways": ["x"] * 16},
        {"summary": "x" * 3001},
    ],
)
def test_invalid_edits_are_rejected(client, notes_id, change):
    notes = client.get(f"/api/notes/{notes_id}").json()
    assert client.put(f"/api/notes/{notes_id}", json=edit_body(notes, **change)).status_code == 422
    assert client.get(f"/api/notes/{notes_id}").json()["title"] == notes["title"]


def test_edit_rejects_a_blank_heading_and_unknown_notes(client, notes_id):
    notes = client.get(f"/api/notes/{notes_id}").json()
    good = notes["sections"][0]["heading"]
    notes["sections"][0]["heading"] = "   "
    assert client.put(f"/api/notes/{notes_id}", json=edit_body(notes)).status_code == 422
    notes["sections"][0]["heading"] = good
    assert client.put("/api/notes/nope", json=edit_body(notes)).status_code == 404


def test_edit_cannot_smuggle_in_unsafe_diagram_lines(client):
    notes_id = make_notes(client, "lllllllllll", "Diagrams", "Tester")
    notes = client.get(f"/api/notes/{notes_id}").json()
    init = "%%{init: {'securityLevel':'loose'}}%%"
    code = f'flowchart LR\n A-->B\n click A href "javascript:alert(1)"\n{init}'
    notes["sections"][0]["ai"]["diagram_mermaid"] = code
    saved = client.put(f"/api/notes/{notes_id}", json=edit_body(notes)).json()
    assert saved["sections"][0]["ai"]["diagram_mermaid"] == "flowchart LR\n A-->B"


def test_video_without_captions_uses_audio_and_is_cached(client, monkeypatch):
    from app import audio
    from app.config import get_settings

    def no_captions_at_all(video_id):
        raise AppError("no_captions")

    def spoken(video_id):
        segments = [{"start": float(t * 5), "duration": 5.0, "text": f"Spoken {t}"} for t in range(12)]
        return youtube.FetchedTranscript(segments, "en", True, True)

    monkeypatch.setattr(get_settings(), "audio_fallback", True)
    monkeypatch.setattr(youtube, "fetch_metadata", lambda _: {"title": "Silent", "channel": "Tester"})
    monkeypatch.setattr(youtube, "fetch_transcript", no_captions_at_all)
    monkeypatch.setattr(audio, "transcribe", spoken)
    job = wait_for(
        client, client.post("/api/notes", json={"url": "https://youtu.be/mmmmmmmmmmm"}).json()["job_id"]
    )
    assert job["status"] == "done", job
    notes = client.get(f"/api/notes/{job['notes_id']}").json()
    assert notes["is_auto_generated"] and notes["has_timestamps"]

    # The same video again is served from those notes, without transcribing twice.
    monkeypatch.setattr(audio, "transcribe", lambda v: pytest.fail("should be cached"))
    again = client.post("/api/notes", json={"url": "https://youtu.be/mmmmmmmmmmm"}).json()["job_id"]
    assert client.get(f"/api/jobs/{again}").json()["notes_id"] == job["notes_id"]
    ask = client.post(f"/api/notes/{job['notes_id']}/ask", json={"question": "What was said?"})
    assert ask.status_code == 200  # questions read the audio transcript
