"""Exports must treat transcript and model text as untrusted: nothing in it may become live markup."""

import io
import re
import zipfile

import pytest
from docx import Document

from app import export

SCRIPT = "<script>alert(1)</script>"
IMAGE = "<img src=x onerror=alert(1)>"
LINK = "[click](javascript:alert(1))"
PIXEL = "![t](https://evil.example/p.png)"
CONTROL = "bad\x00\x0b\x1fchars"
HOSTILE = f"{SCRIPT} {IMAGE} {LINK} {PIXEL} &amp; {CONTROL}"

META = {
    "youtube_id": "dQw4w9WgXcQ",
    "video_title": HOSTILE,
    "channel": HOSTILE,
    "is_auto_generated": True,
    "has_timestamps": True,
}


def make_notes(diagram: str | None = "flowchart LR\n A-->B") -> dict:
    ai = {
        "extra_points": [HOSTILE],
        "simple_example": HOSTILE,
        "practical_example": HOSTILE,
        "diagram_mermaid": diagram,
    }
    section = {
        "heading": HOSTILE,
        "start_sec": 3725,
        "end_sec": 3800,
        "points": [HOSTILE, "plain"],
        "ai": ai,
    }
    return {
        "title": HOSTILE,
        "summary": HOSTILE,
        "sections": [section],
        "key_takeaways": [HOSTILE],
    }


def test_markdown_has_no_live_markup_from_text():
    # Remove the fenced diagram and the trusted notice lines; the rest comes from untrusted text.
    text = export.to_markdown(make_notes(), META)
    prose = re.sub(r"```mermaid.*?```", "", text, flags=re.S)
    assert "<script" not in prose and "<img" not in prose
    assert "&lt;script" in prose and "&amp;amp;" in prose
    # Every bracket from untrusted text is escaped, so no link or image can form.
    assert "](javascript:" not in prose.replace("\\](javascript:", "")
    assert not re.search(r"(?<!\\)\[click\]", prose)
    assert not re.search(r"(?<!\\)!\[t\]", prose)
    assert "https://evil.example/p.png" in prose  # shown as inert text, not fetched


def test_markdown_keeps_timestamp_links_and_diagram():
    text = export.to_markdown(make_notes(), META)
    assert "[▶ 1:02:05](https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3725s)" in text
    assert "```mermaid\nflowchart LR\n A-->B\n```" in text


def test_markdown_without_timestamps_has_no_time_links():
    text = export.to_markdown(make_notes(), {**META, "has_timestamps": False})
    assert "▶" not in text


def test_html_escapes_everything_but_its_own_markup():
    page = export.to_html(make_notes(diagram="flowchart LR\n A-->B <script>x</script>"), META, None)
    assert "<script" not in page and "<img" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "onerror=alert(1)>" not in page  # the tag was escaped, so the attribute is inert text
    # The only links are the ones we build ourselves.
    assert set(re.findall(r"href='([^']*)'", page)) <= {
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&amp;t=3725s",
    }


def test_html_diagram_fallback_is_escaped_code():
    page = export.to_html(make_notes(diagram="A --> B <b>"), META, None)
    assert "<pre>A --&gt; B &lt;b&gt;</pre>" in page


def test_docx_is_valid_and_text_is_literal():
    data = export.to_docx(make_notes(diagram=None), META)
    document = Document(io.BytesIO(data))
    text = "\n".join(p.text for p in document.paragraphs)
    assert SCRIPT in text and "bad" in text and "badchars" in text  # shown as plain text
    assert not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("word/document.xml").decode()
        rels = archive.read("word/_rels/document.xml.rels").decode()
    assert "<script" not in xml  # escaped in the XML, so it cannot be markup
    # Hyperlinks point only at YouTube.
    targets = re.findall(r'Target="(https?://[^"]+)"', rels)
    assert targets and all(t.startswith("https://www.youtube.com/watch?v=dQw4w9WgXcQ") for t in targets)


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Hello, World!", "hello-world.md"),
        ("../../etc/passwd", "etc-passwd.md"),
        ('a"b\r\nSet-Cookie: x', "a-b-set-cookie-x.md"),
        ("日本語", "notes.md"),
        ("x" * 300, "x" * 80 + ".md"),
    ],
)
def test_filename_is_ascii_and_header_safe(title, expected):
    assert export.filename(title, "md") == expected


def test_clock_formats():
    assert export.clock(59) == "0:59"
    assert export.clock(3725) == "1:02:05"
