"""Playlist links and the list of videos in a playlist."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

from .config import get_settings
from .errors import AppError
from .youtube import HOSTS, VIDEO_ID

PLAYLIST_ID = re.compile(r"[A-Za-z0-9_-]{10,64}")
UNAVAILABLE = ("[private video]", "[deleted video]")


@dataclass
class Playlist:
    title: str
    videos: list[dict]  # {"id": str, "title": str}
    truncated: bool  # the playlist has more videos than were taken


def extract_playlist_id(url: str) -> str:
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
    except ValueError:
        raise AppError("invalid_playlist") from None
    candidate = parse_qs(parsed.query).get("list", [""])[0]
    valid_host = parsed.scheme in ("http", "https") and host in HOSTS
    if not valid_host or not PLAYLIST_ID.fullmatch(candidate):
        raise AppError("invalid_playlist")
    if candidate.startswith("RD"):  # "Mix" playlists are generated per viewer and never end
        raise AppError("playlist_mix")
    return candidate


def resolve(playlist_id: str, limit: int | None = None) -> Playlist:
    """Lists a playlist without downloading anything. Only a canonical URL built from the validated
    id is passed on, never the text the user typed."""
    import yt_dlp

    limit = limit or get_settings().max_playlist_videos
    options = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
        "playlistend": limit + 1,  # one extra tells us whether the playlist was cut short
        "socket_timeout": 15,
        "retries": 2,
    }
    if proxy := get_settings().transcript_proxy:
        options["proxy"] = proxy
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            url = f"https://www.youtube.com/playlist?list={playlist_id}"
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise AppError("playlist_unavailable") from exc

    videos, seen = [], set()
    for entry in (info or {}).get("entries") or []:
        video_id = (entry or {}).get("id") or ""
        title = (entry or {}).get("title") or ""
        if not VIDEO_ID.fullmatch(video_id) or video_id in seen or title.lower() in UNAVAILABLE:
            continue
        seen.add(video_id)
        videos.append({"id": video_id, "title": title})
    if not videos:
        raise AppError("playlist_unavailable")
    return Playlist(
        title=(info.get("title") or "").strip(),
        videos=videos[:limit],
        truncated=len(videos) > limit,
    )
