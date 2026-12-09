import sys
import types

import pytest

from app import export, playlist
from app.errors import AppError

LIST_ID = "PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/playlist?list={LIST_ID}",
        f"youtube.com/playlist?list={LIST_ID}&si=abc",
        f"https://m.youtube.com/watch?v=dQw4w9WgXcQ&list={LIST_ID}&index=2",
    ],
)
def test_accepts_playlist_links(url):
    assert playlist.extract_playlist_id(url) == LIST_ID


@pytest.mark.parametrize(
    "url,code",
    [
        ("", "invalid_playlist"),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "invalid_playlist"),
        (f"https://evil.example/playlist?list={LIST_ID}", "invalid_playlist"),
        (f"https://youtube.com.evil.example/playlist?list={LIST_ID}", "invalid_playlist"),
        (f"ftp://www.youtube.com/playlist?list={LIST_ID}", "invalid_playlist"),
        ("https://www.youtube.com/playlist?list=short", "invalid_playlist"),
        ("https://www.youtube.com/playlist?list=" + "a" * 65, "invalid_playlist"),
        ("https://www.youtube.com/playlist?list=PL abc;rm -rf", "invalid_playlist"),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=RDdQw4w9WgXcQ", "playlist_mix"),
    ],
)
def test_rejects_other_links(url, code):
    with pytest.raises(AppError) as error:
        playlist.extract_playlist_id(url)
    assert error.value.code == code


def fake_yt_dlp(monkeypatch, info=None, error=None):
    seen = {}

    class YoutubeDL:
        def __init__(self, options):
            seen["options"] = options

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download):
            seen["url"], seen["download"] = url, download
            if error:
                raise error
            return info

    monkeypatch.setitem(sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=YoutubeDL))
    return seen


def entry(video_id, title="A video"):
    return {"id": video_id, "title": title}


def test_resolve_filters_unusable_entries_and_reports_truncation(monkeypatch):
    info = {
        "title": " My playlist ",
        "entries": [
            entry("aaaaaaaaaaa", "First"),
            entry("aaaaaaaaaaa", "Duplicate"),
            entry("bbbbbbbbbbb", "[Private video]"),
            entry("bbbbbbbbbbb", "[Deleted video]"),
            entry("not-an-id", "Bad id"),
            None,
            entry("ccccccccccc", "Second"),
            entry("ddddddddddd", "Third"),
        ],
    }
    seen = fake_yt_dlp(monkeypatch, info)
    result = playlist.resolve(LIST_ID, limit=2)
    assert [v["id"] for v in result.videos] == ["aaaaaaaaaaa", "ccccccccccc"]
    assert result.title == "My playlist" and result.truncated is True
    # Only a URL we built from the validated id is passed on, and nothing is downloaded.
    assert seen["url"] == f"https://www.youtube.com/playlist?list={LIST_ID}"
    assert seen["download"] is False
    assert seen["options"]["extract_flat"] and seen["options"]["playlistend"] == 3


def test_resolve_not_truncated_when_everything_fits(monkeypatch):
    fake_yt_dlp(monkeypatch, {"title": "T", "entries": [entry("aaaaaaaaaaa")]})
    assert playlist.resolve(LIST_ID, limit=5).truncated is False


@pytest.mark.parametrize("info", [None, {"entries": []}, {"entries": [entry("x", "[Private video]")]}])
def test_resolve_empty_playlist_is_unavailable(monkeypatch, info):
    fake_yt_dlp(monkeypatch, info)
    with pytest.raises(AppError) as error:
        playlist.resolve(LIST_ID)
    assert error.value.code == "playlist_unavailable"


def test_resolve_wraps_library_errors(monkeypatch):
    fake_yt_dlp(monkeypatch, error=RuntimeError("HTTP 404"))
    with pytest.raises(AppError) as error:
        playlist.resolve(LIST_ID)
    assert error.value.code == "playlist_unavailable"


def test_batch_markdown_escapes_titles():
    notes = {"title": "<script>x</script> [a](b)", "summary": "s", "sections": [], "key_takeaways": []}
    meta = {
        "youtube_id": "dQw4w9WgXcQ",
        "channel": "",
        "is_auto_generated": False,
        "has_timestamps": True,
    }
    text = export.batch_markdown("<img src=x onerror=1>", [(notes, meta), (notes, meta)])
    assert "<img" not in text and "<script" not in text
    assert text.count("\n---\n") == 2
    assert "1. &lt;script>x&lt;/script> \\[a\\](b)" in text  # no "<" survives, so no tag can form
