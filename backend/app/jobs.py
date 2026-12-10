"""Runs one job from queued to done or failed."""

import logging

from sqlalchemy import select

from . import audio, youtube
from .config import get_settings
from .db import Job, Notes, Transcript, Video, session_scope
from .errors import MESSAGES, AppError
from .llm import get_llm
from .pipeline.notes import generate_notes
from .pipeline.prompts import PROMPT_VERSION

log = logging.getLogger(__name__)


def _update(job_id: str, **values) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        for key, value in values.items():
            setattr(job, key, value)


def find_cached_notes(db, video_id: str, model: str) -> Notes | None:
    return db.scalars(
        select(Notes)
        .where(
            Notes.video_id == video_id,
            Notes.source.in_(["youtube", "audio"]),
            Notes.model == model,
            Notes.prompt_version == PROMPT_VERSION,
        )
        .order_by(Notes.created_at.desc())
    ).first()


# Failures that audio transcription can work around. Missing, private or unavailable videos cannot.
AUDIO_FALLBACK_CODES = {"no_captions", "transcript_failed", "youtube_blocked"}


def _fetch_transcript(job_id: str, youtube_id: str) -> youtube.FetchedTranscript:
    try:
        return youtube.fetch_transcript(youtube_id)
    except AppError as exc:
        if exc.code not in AUDIO_FALLBACK_CODES or not get_settings().audio_fallback:
            raise
        _update(job_id, stage="transcribing")
        try:
            return audio.transcribe(youtube_id)
        except AppError as audio_error:
            log.warning("Audio fallback for %s failed: %s", youtube_id, audio_error.code)
            # Too long is the more useful answer; otherwise keep the original reason.
            raise audio_error if audio_error.code == "video_too_long" else exc from audio_error


def run_job(job_id: str) -> None:
    try:
        _run(job_id)
    except AppError as exc:
        log.warning("Job %s failed: %s", job_id, exc.code, exc_info=exc.__cause__)
        _update(job_id, status="failed", error_code=exc.code, error_message=exc.message)
    except Exception:
        log.exception("Job %s crashed", job_id)
        _update(job_id, status="failed", error_code="internal", error_message=MESSAGES["internal"])


def _run(job_id: str) -> None:
    settings = get_settings()
    with session_scope() as db:
        job = db.get(Job, job_id)
        # "running" is allowed so a job redelivered after a worker crash is retried.
        if job is None or job.status not in ("queued", "running"):
            return
        job.status, job.stage = "running", "transcript"
        video = db.get(Video, job.video_id)
        transcript = db.get(Transcript, job.transcript_id) if job.transcript_id else None

    llm = get_llm()  # fail fast when no key is configured

    if not video.title:
        metadata = youtube.fetch_metadata(video.youtube_id)
        with session_scope() as db:
            video = db.get(Video, video.id)
            video.title, video.channel = metadata["title"], metadata["channel"]

    if transcript is None:
        fetched = _fetch_transcript(job_id, video.youtube_id)
        if not fetched.segments:
            raise AppError("empty_transcript")
        with session_scope() as db:
            transcript = Transcript(
                video_id=video.id,
                source="audio" if fetched.from_audio else "youtube",
                language=fetched.language,
                is_auto_generated=fetched.is_auto_generated,
                segments=fetched.segments,
            )
            db.add(transcript)
            last = fetched.segments[-1]
            db.get(Video, video.id).duration_sec = int(last["start"] + last["duration"])

    segments = transcript.segments
    too_long = (
        segments[-1]["start"] > settings.max_video_seconds
        # Untimed pasted text is capped by length instead (about 30 characters per second).
        or sum(len(x["text"]) for x in segments) > settings.max_video_seconds * 30
    )
    if too_long:
        raise AppError("video_too_long")

    content = generate_notes(
        llm,
        segments,
        transcript.has_timestamps,
        video.title,
        on_stage=lambda stage: _update(job_id, stage=stage),
    )

    with session_scope() as db:
        notes = Notes(
            video_id=video.id,
            transcript_id=transcript.id,
            content={
                **content,
                "transcript": {
                    "is_auto_generated": transcript.is_auto_generated,
                    "has_timestamps": transcript.has_timestamps,
                },
            },
            source=transcript.source,
            language=transcript.language,
            model=llm.model,
            prompt_version=PROMPT_VERSION,
            input_tokens=llm.input_tokens,
            output_tokens=llm.output_tokens,
        )
        db.add(notes)
        db.flush()
        job = db.get(Job, job_id)
        job.status, job.stage, job.notes_id = "done", "done", notes.id
