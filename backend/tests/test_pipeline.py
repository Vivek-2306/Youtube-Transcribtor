from app.pipeline import schemas as s
from app.pipeline.notes import _enrich, chunk_segments, clean_code, clean_diagram, clean_math, verify


def segments(seconds, step=10):
    return [{"start": float(t), "duration": step, "text": f"line {t}"} for t in range(0, seconds, step)]


def test_short_video_is_one_chunk():
    assert len(chunk_segments(segments(600))) == 1


def test_long_video_chunks_overlap_and_cover_everything():
    source = segments(3600)
    chunks = chunk_segments(source)
    assert [c[0] for c in chunks] == [0, 600, 1200, 1800, 2400, 3000]
    assert chunks[1][1][0]["start"] == 570
    assert {x["start"] for _, part in chunks for x in part} == {x["start"] for x in source}


class Scripted:
    def __init__(self, *results):
        self.results = list(results)

    def generate(self, system, user, schema):
        return self.results.pop(0)


def test_verify_rewrites_once_then_drops():
    def verdict(i, ok, rewrite=None):
        return s.Verdict(id=i, supported=ok, rewrite=rewrite)

    first = [verdict(0, True), verdict(1, False, "fixed"), verdict(2, False, "bad"), verdict(3, False)]
    llm = Scripted(
        s.Verification(verdicts=first),
        s.Verification(verdicts=[verdict(0, True), verdict(1, False)]),
    )
    sections = [{"points": ["a", "b"]}, {"points": ["c", "d"]}]
    assert verify(llm, segments(30), sections) == 2
    assert sections == [{"points": ["a", "fixed"]}, {"points": []}]


def test_clean_diagram_strips_unsafe_lines():
    init = "%%{init: {'securityLevel':'loose'}}%%"
    code = f'```mermaid\n{init}\nflowchart LR\n A-->B\n click A href "x"\n```'
    assert clean_diagram(code) == "flowchart LR\n A-->B"


def test_clean_code_strips_fences_and_checks_language():
    assert clean_code("```python\nprint(1)  \n```", "Python") == ("print(1)", "python")
    assert clean_code("x = 1", "c++") == ("x = 1", "c++")
    assert clean_code("x = 1", "py thon; rm") == ("x = 1", "")  # not a plain language name
    assert clean_code("   \n", "python") == (None, "")
    assert clean_code(None, "python") == (None, "")
    assert clean_code("x" * 5000, "python") == (None, "")  # too long to be a short snippet


def test_clean_math_keeps_lines():
    assert clean_math("Solve 2x = 8\n x = 4  \nAnswer: 4") == "Solve 2x = 8\n x = 4\nAnswer: 4"
    assert clean_math("  ") is None and clean_math(None) is None
    assert clean_math("1" * 2000) is None


def test_enrichment_keeps_snippets_apart_from_the_notes_text():
    extra = s.SectionExtra(
        index=0,
        extra_points=["more"],
        simple_example="a",
        practical_example="b",
        code_language="Python",
        code_snippet="```python\nprint('hi')\n```",
        math_example=None,
        diagram_mermaid=None,
    )
    sections = [{"heading": "H", "points": ["p"]}]
    _enrich(Scripted(s.Enrichment(items=[extra])), list(enumerate(sections)))
    ai = sections[0]["ai"]
    assert ai["code_snippet"] == "print('hi')" and ai["code_language"] == "python"
    assert ai["math_example"] is None
    assert sections[0]["points"] == ["p"]  # source points are untouched
