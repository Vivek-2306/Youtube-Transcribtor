"""Answers a question about one video from its stored transcript."""

import re
from bisect import bisect_left

from ..llm import LLM
from . import prompts
from . import schemas as s
from .notes import _transcript_block

WINDOW_SECONDS = 60
WINDOW_CHARS = 3000
BUDGET_CHARS = 60_000  # about 15k tokens of transcript per question
MAX_CITATIONS = 4
STOP_WORDS = frozenset(
    "the and for are but not you all any can had her was one our out has his how its may new now "
    "old see two way who did get let put say she too use what when where which while with this that "
    "from have they will your about would there their them these those into than then does did "
    "video explain says said mean means".split()
)


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOP_WORDS]


def _windows(segments: list[dict]) -> list[list[dict]]:
    """Consecutive pieces of about a minute (or a few thousand characters when there are no times)."""
    windows: list[list[dict]] = []
    current: list[dict] = []
    size = 0
    for segment in segments:
        if current and (
            segment["start"] - current[0]["start"] >= WINDOW_SECONDS or size >= WINDOW_CHARS
        ):
            windows.append(current)
            current, size = [], 0
        current.append(segment)
        size += len(segment["text"])
    return windows + ([current] if current else [])


def select_context(segments: list[dict], question: str, budget: int = BUDGET_CHARS) -> list[dict]:
    """The whole transcript when it fits, otherwise the windows that share the most words with the
    question, kept in video order."""
    if sum(len(x["text"]) + 8 for x in segments) <= budget:
        return segments
    wanted = set(_words(question))
    scored = []
    for index, window in enumerate(_windows(segments)):
        words = _words(" ".join(x["text"] for x in window))
        matches = sum(w in wanted for w in words)
        distinct = len(wanted.intersection(words))
        scored.append((-(distinct * 10 + matches), index, window))
    chosen, used = [], 0
    for _, index, window in sorted(scored, key=lambda x: x[:2]):
        cost = sum(len(x["text"]) + 8 for x in window)
        if used + cost > budget:
            continue
        chosen.append((index, window))
        used += cost
    return [x for _, window in sorted(chosen, key=lambda c: c[0]) for x in window]


def _plain(text: str, limit: int) -> str:
    """One line with angle brackets removed, so it cannot close one of our data tags."""
    return " ".join(text.split())[:limit].replace("<", "(").replace(">", ")")


def _snap(seconds: int, starts: list[float]) -> int:
    """The start of the transcript line nearest to `seconds`: a citation always lands on a real line."""
    i = bisect_left(starts, seconds)
    near = starts[max(i - 1, 0) : i + 1]
    return int(min(near, key=lambda t: abs(t - seconds)))


def answer_question(
    llm: LLM,
    notes: dict,
    segments: list[dict],
    has_timestamps: bool,
    question: str,
    history: list[tuple[str, str]],
) -> dict:
    context = select_context(segments, question)
    outline = "\n".join(
        (f"[{x['start_sec']}] " if has_timestamps else "- ") + _plain(x["heading"], 200)
        for x in notes["sections"]
    )
    turns = "\n".join(f"Q: {_plain(q, 500)}\nA: {_plain(a, 2000)}" for q, a in history[-6:])
    user = (
        f"<outline>\n{outline}\n</outline>\n\n{_transcript_block(context)}\n\n"
        f"<history>\n{turns}\n</history>\n\n<question>\n{_plain(question, 500)}\n</question>"
    )
    result = llm.generate(prompts.ASK, user, s.Answer)

    covered = result.covered and bool(result.from_video.strip())
    starts = sorted({float(x["start"]) for x in segments})
    citations: list[int] = []
    if covered and has_timestamps and starts:
        for seconds in result.citations[: MAX_CITATIONS * 2]:
            snapped = _snap(seconds, starts)
            if snapped not in citations:
                citations.append(snapped)
    return {
        "covered": covered,
        "from_video": result.from_video.strip() if covered else "",
        "ai_context": result.ai_context.strip(),
        "citations": sorted(citations[:MAX_CITATIONS]),
    }
