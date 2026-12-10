"""Fallback transcript: download a video's audio and transcribe it locally with faster-whisper.

Off by default (AUDIO_FALLBACK=true to enable) and needs `pip install -r requirements-audio.txt`.
Nothing leaves this machine except the download from YouTube.
"""

import logging
import tempfile
import threading
from pathlib import Path

from .config import get_settings
from .errors import AppError
from .youtube import FetchedTranscript

log = logging.getLogger(__name__)

MAX_DOWNLOAD_BYTES = 300 * 1024 * 1024
_model = None
_model_name = ""
_lock = threading.Lock()


def _load_model(name: str):
    global _model, _model_name
    with _lock:
        if _model is None or _model_name != name:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise AppError("transcription_unavailable") from exc
            _model, _model_name = WhisperModel(name, compute_type="int8"), name
        return _model


def _download(video_id: str, folder: str, max_seconds: int) -> Path:
    import yt_dlp

    options = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": f"{folder}/%(id)s.%(ext)s",
        "max_filesize": MAX_DOWNLOAD_BYTES,
        "socket_timeout": 20,
        "retries": 2,
    }
    if proxy := get_settings().transcript_proxy:
        options["proxy"] = proxy
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
            if (info.get("duration") or 0) > max_seconds:
                raise AppError("video_too_long")
            ydl.extract_info(url, download=True)
    except AppError:
        raise
    except Exception as exc:
        raise AppError("transcription_failed") from exc
    files = sorted(Path(folder).glob(f"{video_id}.*"))
    if not files:
        raise AppError("transcription_failed")
    return files[0]


def transcribe(video_id: str) -> FetchedTranscript:
    settings = get_settings()
    max_seconds = min(settings.audio_max_seconds, settings.max_video_seconds)
    model = _load_model(settings.whisper_model)
    with tempfile.TemporaryDirectory(prefix="transcriptor-") as folder:
        path = _download(video_id, folder, max_seconds)
        try:
            pieces, info = model.transcribe(str(path), vad_filter=True, beam_size=1)
            segments = [
                {
                    "start": float(p.start),
                    "duration": float(p.end - p.start),
                    "text": " ".join(p.text.split()),
                }
                for p in pieces
                if p.text.strip()
            ]
        except Exception as exc:
            raise AppError("transcription_failed") from exc
    if not segments:
        raise AppError("transcription_failed")
    # Speech recognition makes mistakes, so it is flagged like auto-generated captions.
    return FetchedTranscript(
        segments, getattr(info, "language", "unknown") or "unknown", True, from_audio=True
    )
