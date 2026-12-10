import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import export, playlist, ratelimit, youtube
from .config import ROOT_DIR, get_settings
from .db import Batch, Job, Notes, Transcript, Video, init_db, session_scope
from .errors import MESSAGES, AppError
from .jobs import find_cached_notes
from .llm import active_model, get_llm
from .notes_edit import EditedNotes, apply_edit
from .pipeline import qa
from .queue import enqueue
from .render import RendererUnavailable

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if get_settings().queue_backend == "inline":
        with session_scope() as db:  # in-process jobs do not survive a restart
            db.execute(
                update(Job)
                .where(Job.status.in_(["queued", "running"]))
                .values(
                    status="failed",
                    error_code="interrupted",
                    error_message=MESSAGES["interrupted"],
                )
            )
    yield


app = FastAPI(title="YouTube Transcriptor", lifespan=lifespan)
# Blocks DNS-rebinding attacks against this unauthenticated local app.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


@app.exception_handler(AppError)
def app_error_handler(request: Request, exc: AppError):
    return JSONResponse({"code": exc.code, "detail": exc.message}, status_code=400)


# Failures that can succeed on a second attempt. The others need the user to change something.
RETRYABLE = {
    "llm_busy",
    "llm_failed",
    "interrupted",
    "queue_unavailable",
    "internal",
    "transcript_failed",
    "youtube_blocked",
}


class Turn(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(max_length=2000)


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    history: list[Turn] = Field(default_factory=list, max_length=6)


class CreatePlaylist(BaseModel):
    url: str = Field(max_length=2000)


class CreateNotes(BaseModel):
    url: str = Field(max_length=2000)
    transcript: str | None = Field(default=None, max_length=400_000)
    force: bool = False


@app.get("/api/health")
def health():
    settings = get_settings()
    return {
        "model": active_model(),
        "llm_configured": settings.llm_provider == "demo" or bool(settings.anthropic_api_key),
    }


@app.post("/api/notes", status_code=202)
def create_notes(body: CreateNotes, request: Request):
    youtube_id = youtube.extract_video_id(body.url)
    manual = (body.transcript or "").strip()
    segments, has_timestamps = youtube.parse_pasted_transcript(manual) if manual else ([], False)
    if manual and not segments:
        raise AppError("empty_transcript")

    with session_scope() as db:
        video = db.scalars(select(Video).where(Video.youtube_id == youtube_id)).first()
        if video is None:
            video = Video(youtube_id=youtube_id)
            db.add(video)
            db.flush()

        if not manual:
            cached = None if body.force else find_cached_notes(db, video.id, active_model())
            if cached:
                job = Job(video_id=video.id, status="done", stage="done", notes_id=cached.id)
                db.add(job)
                db.flush()
                return {"job_id": job.id}
            running = db.scalars(
                select(Job).where(
                    Job.video_id == video.id,
                    Job.status.in_(["queued", "running"]),
                    Job.transcript_id.is_(None),
                )
            ).first()
            if running:
                return {"job_id": running.id}

        if not ratelimit.allow(_client_ip(request)):
            raise HTTPException(429, "Too many requests. Please try again in a while.")

        job = Job(video_id=video.id)
        if manual:
            transcript = Transcript(
                video_id=video.id,
                source="manual",
                language="unknown",
                has_timestamps=has_timestamps,
                segments=segments,
            )
            db.add(transcript)
            db.flush()
            job.transcript_id = transcript.id
        db.add(job)

    try:
        enqueue(job.id)
    except Exception as exc:
        log.exception("Could not queue job")
        with session_scope() as db:
            row = db.get(Job, job.id)
            row.status, row.error_code = "failed", "queue_unavailable"
            row.error_message = MESSAGES["queue_unavailable"]
        raise AppError("queue_unavailable") from exc
    return {"job_id": job.id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None:
            raise HTTPException(404, "Job not found.")
        return {
            "status": job.status,
            "stage": job.stage,
            "notes_id": job.notes_id,
            "error_code": job.error_code,
            "error": job.error_message,
            "retryable": job.status == "failed" and job.error_code in RETRYABLE,
        }


@app.post("/api/jobs/{job_id}/retry", status_code=202)
def retry_job(job_id: str, request: Request):
    """Runs a failed job again, reusing its stored transcript if it has one."""
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None:
            raise HTTPException(404, "Job not found.")
        if job.status != "failed" or job.error_code not in RETRYABLE:
            raise HTTPException(409, "This job cannot be retried.")
        if not ratelimit.allow(request.client.host if request.client else "unknown"):
            raise HTTPException(429, "Too many requests. Please try again in a while.")
        # Conditional update, so two quick clicks queue the job only once.
        claimed = db.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "failed")
            .values(status="queued", stage="queued", error_code=None, error_message=None)
        )
        if claimed.rowcount != 1:
            raise HTTPException(409, "This job cannot be retried.")

    try:
        enqueue(job_id)
    except Exception as exc:
        log.exception("Could not queue job")
        with session_scope() as db:
            row = db.get(Job, job_id)
            row.status, row.error_code = "failed", "queue_unavailable"
            row.error_message = MESSAGES["queue_unavailable"]
        raise AppError("queue_unavailable") from exc
    return {"job_id": job_id}


def _load(notes_id: str) -> tuple[Notes, dict]:
    with session_scope() as db:
        notes = db.get(Notes, notes_id)
        if notes is None:
            raise HTTPException(404, "Notes not found.")
        video = db.get(Video, notes.video_id)
        meta = {
            "youtube_id": video.youtube_id,
            "video_title": video.title,
            "channel": video.channel,
            **notes.content["transcript"],
        }
        return notes, meta


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@app.get("/api/notes")
def list_notes(
    q: str = Query("", max_length=100),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """One page of notes, newest first. q matches the video title or channel."""
    filters = []
    for word in q.split()[:5]:  # every word must match the title or the channel
        pattern = _like(word)
        filters.append(
            or_(Video.title.ilike(pattern, escape="\\"), Video.channel.ilike(pattern, escape="\\"))
        )
    with session_scope() as db:
        total = db.scalar(
            select(func.count(Notes.id)).join(Video, Video.id == Notes.video_id).where(*filters)
        )
        rows = db.execute(
            select(Notes, Video)
            .join(Video, Video.id == Notes.video_id)
            .where(*filters)
            .order_by(Notes.created_at.desc(), Notes.id)
            .limit(limit)
            .offset(offset)
        ).all()
        return {
            "total": total,
            "items": [
                {
                    "id": n.id,
                    "title": n.content["title"],
                    "channel": v.channel,
                    "youtube_id": v.youtube_id,
                    "created_at": n.created_at.isoformat(),
                }
                for n, v in rows
            ],
        }


def _notes_response(notes: Notes, meta: dict) -> dict:
    content = {k: v for k, v in notes.content.items() if k != "transcript"}
    content["edited"] = bool(content.get("edited"))
    content["sections"] = [{**s, "ai": export.ai_of(s)} for s in content["sections"]]
    return {
        "id": notes.id,
        **meta,
        **content,
        "model": notes.model,
        "usage": {"input_tokens": notes.input_tokens, "output_tokens": notes.output_tokens},
    }


@app.get("/api/notes/{notes_id}")
def get_notes(notes_id: str):
    notes, meta = _load(notes_id)
    return _notes_response(notes, meta)


@app.put("/api/notes/{notes_id}")
def edit_notes(notes_id: str, body: EditedNotes):
    """Saves the user's edits to these notes. Timestamps and the source video stay as they were."""
    with session_scope() as db:
        row = db.get(Notes, notes_id)
        if row is None:
            raise HTTPException(404, "Notes not found.")
        row.content = apply_edit(row.content, body)  # a new dict, so the change is saved
    notes, meta = _load(notes_id)
    return _notes_response(notes, meta)


@app.delete("/api/notes/{notes_id}", status_code=204)
def delete_notes(notes_id: str):
    with session_scope() as db:
        notes = db.get(Notes, notes_id)
        if notes is None:
            raise HTTPException(404, "Notes not found.")
        db.delete(notes)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@app.post("/api/notes/{notes_id}/ask")
def ask_about_notes(notes_id: str, body: Ask, request: Request):
    """Answers a question from the transcript the notes were written from."""
    with session_scope() as db:
        notes = db.get(Notes, notes_id)
        if notes is None:
            raise HTTPException(404, "Notes not found.")
        transcript = db.get(Transcript, notes.transcript_id) if notes.transcript_id else None
        if transcript is None:  # notes made before transcripts were linked: the same video's text
            transcript = db.scalars(
                select(Transcript).where(
                    Transcript.video_id == notes.video_id, Transcript.source == notes.source
                )
            ).first()
        if transcript is None:
            raise AppError("transcript_missing")
        content, segments, has_timestamps = notes.content, transcript.segments, transcript.has_timestamps

    if not ratelimit.allow(_client_ip(request)):
        raise HTTPException(429, "Too many requests. Please try again in a while.")
    history = [(turn.question, turn.answer) for turn in body.history]
    return qa.answer_question(get_llm(), content, segments, has_timestamps, body.question, history)


@app.post("/api/playlists", status_code=202)
def create_playlist(body: CreatePlaylist, request: Request):
    """Queues notes for every video in a playlist (up to MAX_PLAYLIST_VIDEOS)."""
    playlist_id = playlist.extract_playlist_id(body.url)
    found = playlist.resolve(playlist_id)
    ip, model = _client_ip(request), active_model()
    items, queued = [], []
    with session_scope() as db:
        for entry in found.videos:
            video = db.scalars(select(Video).where(Video.youtube_id == entry["id"])).first()
            if video is None:
                video = Video(youtube_id=entry["id"])
                db.add(video)
                db.flush()
            item = {"youtube_id": entry["id"], "title": entry["title"], "job_id": None, "skipped": ""}
            cached = find_cached_notes(db, video.id, model)
            running = db.scalars(
                select(Job).where(
                    Job.video_id == video.id,
                    Job.status.in_(["queued", "running"]),
                    Job.transcript_id.is_(None),
                )
            ).first()
            if cached:
                job = Job(video_id=video.id, status="done", stage="done", notes_id=cached.id)
                db.add(job)
                db.flush()
                item["job_id"] = job.id
            elif running:
                item["job_id"] = running.id
            elif not ratelimit.allow(ip):
                item["skipped"] = "rate_limited"  # submit the playlist again later to continue
            else:
                job = Job(video_id=video.id)
                db.add(job)
                db.flush()
                item["job_id"] = job.id
                queued.append(job.id)
            items.append(item)
        batch = Batch(playlist_id=playlist_id, title=found.title, truncated=found.truncated, items=items)
        db.add(batch)
        db.flush()
        batch_id = batch.id

    for job_id in queued:
        try:
            enqueue(job_id)
        except Exception:
            log.exception("Could not queue job")
            with session_scope() as db:
                row = db.get(Job, job_id)
                row.status, row.error_code = "failed", "queue_unavailable"
                row.error_message = MESSAGES["queue_unavailable"]
    return {"batch_id": batch_id}


def _batch_items(db, batch: Batch) -> list[dict]:
    job_ids = [i["job_id"] for i in batch.items if i["job_id"]]
    jobs = {j.id: j for j in db.scalars(select(Job).where(Job.id.in_(job_ids)))}
    out = []
    for item in batch.items:
        job = jobs.get(item["job_id"])
        skipped_error = MESSAGES["rate_limited"] if item["skipped"] else None
        out.append(
            {
                "youtube_id": item["youtube_id"],
                "title": item["title"],
                "status": job.status if job else "skipped",
                "stage": job.stage if job else "",
                "job_id": item["job_id"],
                "notes_id": job.notes_id if job else None,
                "error": job.error_message if job else skipped_error,
                "retryable": bool(job and job.status == "failed" and job.error_code in RETRYABLE),
            }
        )
    return out


@app.get("/api/batches/{batch_id}")
def get_batch(batch_id: str):
    with session_scope() as db:
        batch = db.get(Batch, batch_id)
        if batch is None:
            raise HTTPException(404, "Batch not found.")
        items = _batch_items(db, batch)
        return {
            "id": batch.id,
            "title": batch.title,
            "truncated": batch.truncated,
            "items": items,
            "finished": all(i["status"] in ("done", "failed", "skipped") for i in items),
        }


@app.get("/api/batches/{batch_id}/export")
def export_batch(batch_id: str, format: Literal["md"] = "md"):
    """Every finished notes in the batch as one Markdown file."""
    with session_scope() as db:
        batch = db.get(Batch, batch_id)
        if batch is None:
            raise HTTPException(404, "Batch not found.")
        notes_ids = [i["notes_id"] for i in _batch_items(db, batch) if i["notes_id"]]
        title = batch.title
    parts = []
    for notes_id in notes_ids:
        try:
            notes, meta = _load(notes_id)
        except HTTPException:  # deleted since the job finished
            continue
        parts.append((notes.content, meta))
    if not parts:
        raise HTTPException(409, "None of the notes in this batch are ready yet.")
    data = export.batch_markdown(title, parts).encode()
    name = export.filename(title or "playlist", "md")
    return Response(
        data,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


EXPORTS = {
    "md": ("text/markdown; charset=utf-8", lambda n, m: export.to_markdown(n, m).encode()),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        export.to_docx,
    ),
    "pdf": ("application/pdf", export.to_pdf),
}


@app.get("/api/notes/{notes_id}/export")
def export_notes(notes_id: str, format: Literal["md", "docx", "pdf"]):
    notes, meta = _load(notes_id)
    media_type, build = EXPORTS[format]
    try:
        data = build(notes.content, meta)
    except RendererUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    name = export.filename(notes.content["title"], format)  # ASCII letters, digits and dashes
    return Response(
        data,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


_dist = ROOT_DIR / "frontend" / "dist"
if _dist.is_dir():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")
