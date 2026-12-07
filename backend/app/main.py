import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import export, ratelimit, youtube
from .config import ROOT_DIR, get_settings
from .db import Job, Notes, Transcript, Video, init_db, session_scope
from .errors import MESSAGES, AppError
from .jobs import find_cached_notes
from .llm import active_model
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

        if not ratelimit.allow(request.client.host if request.client else "unknown"):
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
        }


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


@app.get("/api/notes")
def list_notes():
    with session_scope() as db:
        rows = db.execute(
            select(Notes, Video)
            .join(Video, Video.id == Notes.video_id)
            .order_by(Notes.created_at.desc())
            .limit(30)
        ).all()
        return [
            {"id": n.id, "title": n.content["title"], "channel": v.channel, "youtube_id": v.youtube_id}
            for n, v in rows
        ]


@app.get("/api/notes/{notes_id}")
def get_notes(notes_id: str):
    notes, meta = _load(notes_id)
    content = {k: v for k, v in notes.content.items() if k != "transcript"}
    return {
        "id": notes.id,
        **meta,
        **content,
        "model": notes.model,
        "usage": {"input_tokens": notes.input_tokens, "output_tokens": notes.output_tokens},
    }


@app.delete("/api/notes/{notes_id}", status_code=204)
def delete_notes(notes_id: str):
    with session_scope() as db:
        notes = db.get(Notes, notes_id)
        if notes is None:
            raise HTTPException(404, "Notes not found.")
        db.delete(notes)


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
