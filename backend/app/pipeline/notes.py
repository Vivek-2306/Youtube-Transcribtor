"""Transcript to notes: chunk, write, verify, summarise, enrich, check diagrams."""

import json
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from ..errors import AppError
from ..llm import LLM
from ..render import DiagramRenderer, RendererUnavailable
from . import prompts
from . import schemas as s

log = logging.getLogger(__name__)

CHUNK_SECONDS = 600
OVERLAP_SECONDS = 30
SINGLE_CALL_SECONDS = 900
CHUNK_CHARS = 12000  # used when there are no timestamps
ENRICH_BATCH = 5
WORKERS = 4


def chunk_segments(segments: list[dict], has_timestamps: bool = True) -> list[tuple[int, list]]:
    """Returns (new_from_sec, segments); earlier lines in a chunk are overlap context."""
    if not has_timestamps:
        chunks, current, size = [], [], 0
        for segment in segments:
            current.append(segment)
            size += len(segment["text"])
            if size >= CHUNK_CHARS:
                chunks.append((0, current))
                current, size = [], 0
        return chunks + ([(0, current)] if current else [])

    end = segments[-1]["start"]
    if end <= SINGLE_CALL_SECONDS:
        return [(0, segments)]
    chunks = []
    start = 0
    while start <= end:
        stop = start + CHUNK_SECONDS
        if end - stop < CHUNK_SECONDS / 3:  # fold a short tail into the last chunk
            stop = int(end) + 1
        part = [x for x in segments if start - OVERLAP_SECONDS <= x["start"] < stop]
        if any(x["start"] >= start for x in part):
            chunks.append((start, part))
        start = stop
    return chunks


def _transcript_block(segments: list[dict]) -> str:
    # Angle brackets are replaced so caption text cannot close the data tag.
    lines = (f"[{int(x['start'])}] {x['text']}".replace("<", "(").replace(">", ")") for x in segments)
    return "<transcript>\n" + "\n".join(lines) + "\n</transcript>"


def _write(llm: LLM, new_from: int, segments: list[dict]) -> list[dict]:
    user = _transcript_block(segments)
    if new_from:
        user += (
            f"\n\nLines before [{new_from}] are context already covered. "
            f"Only write sections about content from [{new_from}] onward."
        )
    draft = llm.generate(prompts.WRITE, user, s.DraftSections)
    low, high = int(segments[0]["start"]), int(segments[-1]["start"] + segments[-1]["duration"])
    sections = []
    for section in draft.sections:
        points = [p.strip() for p in section.points if p.strip()]
        if not points:
            continue
        start = min(max(section.start_sec, low), high)
        sections.append(
            {
                "heading": section.heading.strip(),
                "start_sec": start,
                "end_sec": min(max(section.end_sec, start), high),
                "points": points,
            }
        )
    return sections


def _check(llm: LLM, segments: list[dict], points: list[str]) -> dict[int, s.Verdict]:
    numbered = "\n".join(f"{i}. {p}" for i, p in enumerate(points))
    result = llm.generate(
        prompts.VERIFY,
        f"{_transcript_block(segments)}\n\n<sections>\n{numbered}\n</sections>",
        s.Verification,
    )
    return {v.id: v for v in result.verdicts}


def verify(llm: LLM, segments: list[dict], sections: list[dict]) -> int:
    """Rewrites unsupported points once, then drops what still fails. Returns the number dropped."""
    points = [p for section in sections for p in section["points"]]
    if not points:
        return 0
    verdicts = _check(llm, segments, points)
    final: list[str | None] = list(points)
    rewritten: dict[int, str] = {}
    for i in range(len(points)):
        verdict = verdicts.get(i)
        if verdict and not verdict.supported:
            final[i] = None
            if verdict.rewrite and verdict.rewrite.strip():
                rewritten[i] = verdict.rewrite.strip()
    if rewritten:
        ids = list(rewritten)
        second = _check(llm, segments, [rewritten[i] for i in ids])
        for position, i in enumerate(ids):
            verdict = second.get(position)
            if verdict is None or verdict.supported:
                final[i] = rewritten[i]
    cursor = iter(final)
    for section in sections:
        section["points"] = [p for p in [next(cursor) for _ in section["points"]] if p]
    return sum(p is None for p in final)


def clean_diagram(code: str | None) -> str | None:
    if not code:
        return None
    code = re.sub(r"^\s*```(?:mermaid)?\s*|\s*```\s*$", "", code.strip())
    code = re.sub(r"%%\{.*?\}%%", "", code, flags=re.S)
    lines = [ln for ln in code.splitlines() if not ln.strip().startswith(("click ", "```"))]
    return "\n".join(lines).strip() or None


LANGUAGE = re.compile(r"[a-z0-9+#.-]{1,20}")
MAX_CODE_CHARS = 4000
MAX_MATH_CHARS = 1500


def clean_code(code: str | None, language: str) -> tuple[str | None, str]:
    """Strips fences and bounds the size; returns (code, language)."""
    if not code or not code.strip():
        return None, ""
    code = re.sub(r"^\s*```[^\n]*\n|\n?```\s*$", "", code.strip("\n"))
    code = "\n".join(line.rstrip() for line in code.splitlines()).strip("\n")
    if not code or len(code) > MAX_CODE_CHARS:
        return None, ""
    language = language.strip().lower()
    return code, language if LANGUAGE.fullmatch(language) else ""


def clean_math(text: str | None) -> str | None:
    if not text or not text.strip():
        return None
    text = "\n".join(line.rstrip() for line in text.strip().splitlines())
    return text if len(text) <= MAX_MATH_CHARS else None


def _sections_block(batch: list[tuple[int, dict]]) -> str:
    body = "\n".join(
        f'<section index="{i}" heading={json.dumps(x["heading"])}>\n'
        + "\n".join(f"- {p}" for p in x["points"])
        + "\n</section>"
        for i, x in batch
    )
    return f"<sections>\n{body}\n</sections>"


def _enrich(llm: LLM, batch: list[tuple[int, dict]]) -> None:
    result = llm.generate(prompts.ENRICH, _sections_block(batch), s.Enrichment)
    by_index = {item.index: item for item in result.items}
    for index, section in batch:
        item = by_index.get(index)
        if item:
            code, language = clean_code(item.code_snippet, item.code_language)
            section["ai"] = {
                "extra_points": item.extra_points,
                "simple_example": item.simple_example,
                "practical_example": item.practical_example,
                "code_snippet": code,
                "code_language": language,
                "math_example": clean_math(item.math_example),
                "diagram_mermaid": clean_diagram(item.diagram_mermaid),
            }


def check_diagrams(llm: LLM, sections: list[dict]) -> None:
    with_diagram = [x for x in sections if x["ai"]["diagram_mermaid"]]
    if not with_diagram:
        return
    try:
        with DiagramRenderer() as renderer:
            for section in with_diagram:
                code = section["ai"]["diagram_mermaid"]
                error = renderer.error_for(code)
                if not error:
                    continue
                try:
                    fix = llm.generate(
                        prompts.FIX_DIAGRAM,
                        f"<diagram>\n{code}\n</diagram>\nRender error: {error[:500]}",
                        s.DiagramFix,
                    )
                    code = clean_diagram(fix.diagram_mermaid)
                except AppError:
                    code = None
                if code and renderer.error_for(code):
                    code = None
                section["ai"]["diagram_mermaid"] = code
    except RendererUnavailable as exc:
        # The browser hides diagrams it cannot draw, so notes are still usable.
        log.warning("Diagrams not checked: %s", exc)


def generate_notes(
    llm: LLM,
    segments: list[dict],
    has_timestamps: bool,
    video_title: str,
    on_stage: Callable[[str], None] = lambda stage: None,
) -> dict:
    if not segments:
        raise AppError("empty_transcript")
    chunks = chunk_segments(segments, has_timestamps)

    with ThreadPoolExecutor(WORKERS) as pool:
        on_stage("writing")
        drafts = list(pool.map(lambda c: _write(llm, *c), chunks))
        on_stage("verifying")
        list(pool.map(lambda c, d: verify(llm, c[1], d), chunks, drafts))
        sections = [x for draft in drafts for x in draft if x["points"]]
        if not sections:
            raise AppError("llm_failed", "No notes could be supported by this transcript.")
        for section in sections:
            section["ai"] = {
                "extra_points": [],
                "simple_example": "",
                "practical_example": "",
                "code_snippet": None,
                "code_language": "",
                "math_example": None,
                "diagram_mermaid": None,
            }

        on_stage("enriching")
        indexed = list(enumerate(sections))
        batches = [indexed[i : i + ENRICH_BATCH] for i in range(0, len(indexed), ENRICH_BATCH)]
        overview_future = pool.submit(
            llm.generate,
            prompts.OVERVIEW,
            f"Video title: {json.dumps(video_title)}\n{_sections_block(indexed)}",
            s.Overview,
        )
        list(pool.map(lambda b: _enrich(llm, b), batches))
        overview = overview_future.result()

    on_stage("diagrams")
    check_diagrams(llm, sections)

    return {
        "title": overview.title or video_title,
        "summary": overview.summary,
        "sections": sections,
        "key_takeaways": overview.key_takeaways,
    }
