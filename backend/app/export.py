"""Builds Markdown, Word and PDF downloads from the stored notes JSON."""

import html
import io
import logging
import re
from contextlib import contextmanager

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from .render import DiagramRenderer, RendererUnavailable

log = logging.getLogger(__name__)

AUTO_NOTICE = "Based on auto-generated captions, which can contain errors."
VISUAL_NOTICE = "Content shown only on screen (slides, code) is not included."
EXAMPLES = (("simple_example", "Simple"), ("practical_example", "Practical"))


EMPTY_AI = {
    "extra_points": [],
    "simple_example": "",
    "practical_example": "",
    "code_snippet": None,
    "code_language": "",
    "math_example": None,
    "diagram_mermaid": None,
}


def ai_of(section: dict) -> dict:
    """The AI block with every key present, so notes made before snippets existed still export."""
    ai = {**EMPTY_AI, **section.get("ai", {})}
    ai["code_language"] = re.sub(r"[^a-z0-9+#.-]", "", str(ai["code_language"] or "").lower())[:20]
    return ai


def _snippets(ai: dict) -> list[tuple[str, str, str]]:
    """(label, text, fence language) for the code and maths examples that are present."""
    language = ai["code_language"]
    found = []
    if ai["code_snippet"]:
        label = f"Code example ({language})" if language else "Code example"
        found.append((label, ai["code_snippet"], language))
    if ai["math_example"]:
        found.append(("Math example", ai["math_example"], "text"))
    return found


def _fence(code: str, language: str = "") -> list[str]:
    """A fenced block whose fence is longer than any run of backticks inside, so code cannot close it."""
    longest = max((len(run) for run in re.findall(r"`+", code)), default=0)
    fence = "`" * max(3, longest + 1)
    return [f"{fence}{language}", code, fence]


def clock(seconds: int) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def video_link(meta: dict, seconds: int | None = None) -> str:
    url = f"https://www.youtube.com/watch?v={meta['youtube_id']}"
    return url if seconds is None else f"{url}&t={int(seconds)}s"


def filename(title: str, extension: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()[:80] or "notes"
    return f"{slug}.{extension}"


def _notices(meta: dict) -> list[str]:
    return ([AUTO_NOTICE] if meta["is_auto_generated"] else []) + [VISUAL_NOTICE]


# --- Markdown ---------------------------------------------------------------


def _md(text: str) -> str:
    """Neutralise raw HTML and Markdown links/images in generated text."""
    text = " ".join(text.split()).replace("&", "&amp;").replace("<", "&lt;")
    return text.replace("[", "\\[").replace("]", "\\]")


def to_markdown(notes: dict, meta: dict) -> str:
    out = [f"# {_md(notes['title'])}", "", f"Source: <{video_link(meta)}>"]
    if meta["channel"]:
        out.append(f"Channel: {_md(meta['channel'])}")
    out += ["", *[f"> {n}" for n in _notices(meta)], "", "## Summary", "", _md(notes["summary"])]
    for section in notes["sections"]:
        out += ["", f"## {_md(section['heading'])}", ""]
        if meta["has_timestamps"]:
            start = section["start_sec"]
            out += [f"[▶ {clock(start)}]({video_link(meta, start)})", ""]
        out += [f"- {_md(p)}" for p in section["points"]]
        ai = ai_of(section)
        if any(ai.values()):
            out += ["", "### AI explanation", ""]
            out += [f"- {_md(p)}" for p in ai["extra_points"]]
            for key, name in EXAMPLES:
                if ai[key]:
                    out += ["", f"**{name} example:** {_md(ai[key])}"]
            for label, text, language in _snippets(ai):
                out += ["", f"**{_md(label)}:**", "", *_fence(text, language)]
            if ai["diagram_mermaid"]:
                out += ["", "```mermaid", ai["diagram_mermaid"], "```"]
    out += ["", "## Key takeaways", ""] + [f"- {_md(t)}" for t in notes["key_takeaways"]]
    return "\n".join(out) + "\n"


def batch_markdown(title: str, parts: list[tuple[dict, dict]]) -> str:
    """One document holding every notes in a batch, with a contents list on top."""
    out = [f"# {_md(title or 'Playlist notes')}", "", "Contents:", ""]
    out += [f"{i}. {_md(notes['title'])}" for i, (notes, _) in enumerate(parts, 1)]
    for notes, meta in parts:
        out += ["", "---", "", to_markdown(notes, meta)]
    return "\n".join(out) + "\n"


# --- Word -------------------------------------------------------------------


def _safe(text: str) -> str:
    """Remove control characters that are illegal in XML."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)


def _hyperlink(paragraph, url: str, text: str) -> None:
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
    run = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1F5FBF")
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    props.extend([color, underline])
    body = OxmlElement("w:t")
    body.text = text
    run.extend([props, body])
    link.append(run)
    paragraph._p.append(link)


@contextmanager
def _optional_renderer(needed: bool):
    """Yields a renderer, or None when it is not needed or not available."""
    if not needed:
        yield None
        return
    context = DiagramRenderer()
    try:
        renderer = context.__enter__()
    except RendererUnavailable as exc:
        log.warning("%s", exc)
        yield None
        return
    try:
        yield renderer
    finally:
        context.__exit__(None, None, None)


def _add_diagram(document, renderer: DiagramRenderer | None, code: str) -> None:
    if renderer:
        try:
            image = renderer.png(code)
            # Fit within 6in wide and 7in tall. PNG size is stored at bytes 16-24.
            width, height = (int.from_bytes(image[i : i + 4], "big") for i in (16, 20))
            inches = min(6.0, width / 192, 7.0 * width / height)
            document.add_picture(io.BytesIO(image), width=Inches(inches))
            return
        except Exception:
            log.warning("Could not draw a diagram", exc_info=True)
    run = document.add_paragraph().add_run(_safe(code))
    run.font.name = "Consolas"
    run.font.size = Pt(9)


def to_docx(notes: dict, meta: dict) -> bytes:
    document = Document()
    document.styles["Normal"].font.name = "Calibri"
    document.styles["Normal"].font.size = Pt(11)
    document.add_heading(_safe(notes["title"]), 0)
    source = document.add_paragraph("Source: ")
    _hyperlink(source, video_link(meta), video_link(meta))
    if meta["channel"]:
        document.add_paragraph(_safe(f"Channel: {meta['channel']}"))
    for notice in _notices(meta):
        document.add_paragraph().add_run(notice).italic = True
    document.add_heading("Summary", 1)
    document.add_paragraph(_safe(notes["summary"]))

    needs_diagrams = any(x["ai"]["diagram_mermaid"] for x in notes["sections"])
    with _optional_renderer(needs_diagrams) as renderer:
        for section in notes["sections"]:
            document.add_heading(_safe(section["heading"]), 1)
            if meta["has_timestamps"]:
                start = section["start_sec"]
                _hyperlink(document.add_paragraph(), video_link(meta, start), f"▶ {clock(start)}")
            for point in section["points"]:
                document.add_paragraph(_safe(point), style="List Bullet")
            ai = ai_of(section)
            if not any(ai.values()):
                continue
            label = document.add_heading("AI explanation", 2)
            label.runs[0].font.color.rgb = RGBColor(0x6D, 0x28, 0xD9)
            for point in ai["extra_points"]:
                document.add_paragraph(_safe(point), style="List Bullet")
            for key, name in EXAMPLES:
                if ai[key]:
                    paragraph = document.add_paragraph()
                    paragraph.add_run(f"{name} example: ").bold = True
                    paragraph.add_run(_safe(ai[key]))
            for label, text, _ in _snippets(ai):
                document.add_paragraph().add_run(f"{_safe(label)}:").bold = True
                run = document.add_paragraph().add_run(_safe(text))
                run.font.name = "Consolas"
                run.font.size = Pt(9)
            if ai["diagram_mermaid"]:
                _add_diagram(document, renderer, ai["diagram_mermaid"])

    document.add_heading("Key takeaways", 1)
    for takeaway in notes["key_takeaways"]:
        document.add_paragraph(_safe(takeaway), style="List Bullet")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# --- PDF --------------------------------------------------------------------

CSS = """
body{font-family:'Segoe UI',system-ui,sans-serif;font-size:11pt;line-height:1.5;color:#1f2937}
h1{font-size:21pt;line-height:1.25} h2{font-size:15pt;margin-top:22px;break-after:avoid}
a{color:#1f5fbf} .notice{color:#6b7280;font-style:italic;margin:0}
.ai{border-left:3px solid #7c3aed;background:#f5f3ff;padding:8px 14px;margin-top:10px}
.ai h3{margin:0;color:#6d28d9;font-size:11pt}
figure{margin:10px 0;break-inside:avoid;text-align:center} figure svg{max-width:100%;max-height:200mm}
pre{white-space:pre-wrap;font-size:9pt}
"""


def _bullets(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{html.escape(i)}</li>" for i in items) + "</ul>" if items else ""


def to_html(notes: dict, meta: dict, renderer: DiagramRenderer | None) -> str:
    esc = html.escape
    out = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        f"<style>{CSS}</style></head><body><h1>{esc(notes['title'])}</h1>",
        f"<p>Source: <a href='{video_link(meta)}'>{video_link(meta)}</a>",
        f"<br>Channel: {esc(meta['channel'])}</p>" if meta["channel"] else "</p>",
        *[f"<p class='notice'>{n}</p>" for n in _notices(meta)],
        f"<h2>Summary</h2><p>{esc(notes['summary'])}</p>",
    ]
    for section in notes["sections"]:
        out.append(f"<h2>{esc(section['heading'])}</h2>")
        if meta["has_timestamps"]:
            start = section["start_sec"]
            out.append(f"<a href='{esc(video_link(meta, start))}'>▶ {clock(start)}</a>")
        out.append(_bullets(section["points"]))
        ai = ai_of(section)
        if not any(ai.values()):
            continue
        out.append("<div class='ai'><h3>AI explanation</h3>" + _bullets(ai["extra_points"]))
        for key, name in EXAMPLES:
            if ai[key]:
                out.append(f"<p><b>{name} example:</b> {esc(ai[key])}</p>")
        for label, text, _ in _snippets(ai):
            out.append(f"<p><b>{esc(label)}:</b></p><pre>{esc(text)}</pre>")
        code = ai["diagram_mermaid"]
        if code:
            figure = f"<pre>{esc(code)}</pre>"
            if renderer:
                try:
                    figure = f"<figure>{renderer.svg(code)}</figure>"
                except Exception:
                    log.warning("Could not draw a diagram", exc_info=True)
            out.append(figure)
        out.append("</div>")
    out.append(f"<h2>Key takeaways</h2>{_bullets(notes['key_takeaways'])}</body></html>")
    return "".join(out)


def to_pdf(notes: dict, meta: dict) -> bytes:
    with DiagramRenderer() as renderer:
        try:
            body = to_html(notes, meta, renderer)
        except RendererUnavailable:
            body = to_html(notes, meta, None)
        return renderer.pdf(body)
