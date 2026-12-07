from app.pipeline import schemas as s
from app.pipeline.notes import chunk_segments, clean_diagram, verify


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
