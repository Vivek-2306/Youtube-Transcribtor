"""Link validation, transcript fetching and pasted-transcript parsing."""

import re
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import httpx

from .config import get_settings
from .errors import AppError

HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
TIMESTAMP = re.compile(r"^\s*[\[(]?(?:(\d{1,2}):)?(\d{1,3}):([0-5]\d)(?:[.,]\d+)?[\])]?\s*[-–:]?\s*")


@dataclass
class FetchedTranscript:
    segments: list[dict]  # {"start": float, "duration": float, "text": str}
    language: str
    is_auto_generated: bool
    from_audio: bool = False


def extract_video_id(url: str) -> str:
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
    except ValueError:
        raise AppError("invalid_url") from None
    candidate = ""
    if parsed.scheme in ("http", "https"):
        parts = [p for p in parsed.path.split("/") if p]
        if host == "youtu.be" and parts:
            candidate = parts[0]
        elif host in HOSTS:
            if parts == ["watch"]:
                candidate = parse_qs(parsed.query).get("v", [""])[0]
            elif len(parts) >= 2 and parts[0] in ("shorts", "embed", "live"):
                candidate = parts[1]
    if not VIDEO_ID.fullmatch(candidate):
        raise AppError("invalid_url")
    return candidate


def fetch_metadata(video_id: str) -> dict:
    """Title and channel via oEmbed. Best effort: never fails the job."""
    try:
        response = httpx.get(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()
        return {"title": data.get("title", ""), "channel": data.get("author_name", "")}
    except (httpx.HTTPError, ValueError):
        return {"title": "", "channel": ""}


def _pick(transcripts: list):
    """English manual, then English auto, then any manual, then any."""

    def rank(t):
        return (not t.language_code.startswith("en"), t.is_generated)

    return min(transcripts, key=rank) if transcripts else None


def fetch_transcript(video_id: str, attempts: int = 3) -> FetchedTranscript:
    from youtube_transcript_api import YouTubeTranscriptApi
    from youtube_transcript_api import _errors as yt
    from youtube_transcript_api.proxies import GenericProxyConfig

    proxy = get_settings().transcript_proxy
    proxy_config = GenericProxyConfig(http_url=proxy, https_url=proxy) if proxy else None

    for attempt in range(attempts):
        try:
            api = YouTubeTranscriptApi(proxy_config=proxy_config)
            chosen = _pick(list(api.list(video_id)))
            if chosen is None:
                raise AppError("no_captions")
            segments = [
                {"start": s.start, "duration": s.duration, "text": " ".join(s.text.split())}
                for s in chosen.fetch()
                if s.text.strip()
            ]
            return FetchedTranscript(segments, chosen.language_code, chosen.is_generated)
        except (yt.TranscriptsDisabled, yt.NoTranscriptFound):
            raise AppError("no_captions") from None
        except yt.AgeRestricted:
            raise AppError("age_restricted") from None
        except (yt.VideoUnavailable, yt.VideoUnplayable, yt.InvalidVideoId):
            raise AppError("video_unavailable") from None
        except AppError:
            raise
        except Exception as exc:  # blocked, network error or library breakage
            if attempt < attempts - 1:
                time.sleep(2 ** (attempt + 1))
                continue
            blocked = isinstance(exc, (yt.RequestBlocked, yt.IpBlocked))
            raise AppError("youtube_blocked" if blocked else "transcript_failed") from exc
    raise AppError("transcript_failed")


def parse_pasted_transcript(text: str) -> tuple[list[dict], bool]:
    """Accepts '1:23 words' lines, YouTube's panel copy (time on its own line) or plain text."""
    segments: list[dict] = []
    pending: float | None = None
    timed = 0
    for line in text.splitlines():
        line = line.strip()
        if not line or line.upper() == "WEBVTT" or line.isdigit():
            continue
        match = TIMESTAMP.match(line)
        if match:
            hours, minutes, seconds = (int(g or 0) for g in match.groups())
            pending = float(hours * 3600 + minutes * 60 + seconds)
            line = line[match.end() :].strip()
            if line.startswith("-->") or not line:
                continue
        if pending is not None:
            timed += 1
        start = pending if pending is not None else (segments[-1]["start"] if segments else 0.0)
        segments.append({"start": start, "duration": 0.0, "text": line})
        pending = None
    has_timestamps = timed >= 2
    segments.sort(key=lambda s: s["start"])
    if not has_timestamps:
        for segment in segments:
            segment["start"] = 0.0
    return segments, has_timestamps
