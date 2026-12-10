from pydantic import BaseModel


class DraftSection(BaseModel):
    heading: str
    start_sec: int
    end_sec: int
    points: list[str]


class DraftSections(BaseModel):
    sections: list[DraftSection]


class Verdict(BaseModel):
    id: int
    supported: bool
    rewrite: str | None


class Verification(BaseModel):
    verdicts: list[Verdict]


class Overview(BaseModel):
    title: str
    summary: str
    key_takeaways: list[str]


class SectionExtra(BaseModel):
    index: int
    extra_points: list[str]
    simple_example: str
    practical_example: str
    code_language: str
    code_snippet: str | None
    math_example: str | None
    diagram_mermaid: str | None


class Enrichment(BaseModel):
    items: list[SectionExtra]


class DiagramFix(BaseModel):
    diagram_mermaid: str | None


class Answer(BaseModel):
    covered: bool
    from_video: str
    ai_context: str
    citations: list[int]
