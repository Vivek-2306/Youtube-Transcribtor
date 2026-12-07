import pytest

from app.errors import AppError
from app.youtube import extract_video_id, parse_pasted_transcript

ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/watch?v={ID}&t=10s",
        f"youtube.com/watch?v={ID}",
        f"https://youtu.be/{ID}?si=abc",
        f"https://www.youtube.com/shorts/{ID}",
        f"https://m.youtube.com/live/{ID}",
    ],
)
def test_accepts_youtube_links(url):
    assert extract_video_id(url) == ID


@pytest.mark.parametrize(
    "url",
    [
        "",
        "hello",
        f"https://evil.com/watch?v={ID}",
        f"https://youtube.com.evil.com/watch?v={ID}",
        f"https://youtube.com@evil.com/watch?v={ID}",
        f"ftp://youtube.com/watch?v={ID}",
        "https://youtube.com/watch?v=short",
        "https://[bad",
    ],
)
def test_rejects_other_links(url):
    with pytest.raises(AppError):
        extract_video_id(url)


def test_pasted_transcript_formats():
    segments, timed = parse_pasted_transcript("0:05\nhello\n1:02:03 world")
    assert timed
    assert [(s["start"], s["text"]) for s in segments] == [(5.0, "hello"), (3723.0, "world")]
    segments, timed = parse_pasted_transcript("just some\nplain text")
    assert not timed and len(segments) == 2
