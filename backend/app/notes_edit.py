"""Validation for notes edited by the user. Edited text is as untrusted as generated text."""

from pydantic import BaseModel, Field, field_validator

from .pipeline.notes import clean_code, clean_diagram


def _line(text: str) -> str:
    return " ".join(text.split())


class EditedAi(BaseModel):
    extra_points: list[str] = Field(default_factory=list, max_length=10)
    simple_example: str = Field(default="", max_length=1500)
    practical_example: str = Field(default="", max_length=1500)
    code_snippet: str | None = Field(default=None, max_length=4000)
    code_language: str = Field(default="", max_length=20)
    math_example: str | None = Field(default=None, max_length=1500)
    diagram_mermaid: str | None = Field(default=None, max_length=4000)

    @field_validator("extra_points")
    @classmethod
    def _points(cls, items: list[str]) -> list[str]:
        if any(len(i) > 600 for i in items):
            raise ValueError("A point is too long.")
        return [p for p in (_line(i) for i in items) if p]


class EditedSection(BaseModel):
    heading: str = Field(max_length=200)
    start_sec: int = Field(ge=0, le=10**6)
    end_sec: int = Field(ge=0, le=10**6)
    points: list[str] = Field(max_length=30)
    ai: EditedAi = Field(default_factory=EditedAi)

    @field_validator("heading")
    @classmethod
    def _heading(cls, value: str) -> str:
        value = _line(value)
        if not value:
            raise ValueError("A section needs a heading.")
        return value

    @field_validator("points")
    @classmethod
    def _points(cls, items: list[str]) -> list[str]:
        if any(len(i) > 1000 for i in items):
            raise ValueError("A point is too long.")
        return [p for p in (_line(i) for i in items) if p]


class EditedNotes(BaseModel):
    title: str = Field(max_length=300)
    summary: str = Field(max_length=3000)
    sections: list[EditedSection] = Field(min_length=1, max_length=80)
    key_takeaways: list[str] = Field(max_length=15)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        value = _line(value)
        if not value:
            raise ValueError("The notes need a title.")
        return value

    @field_validator("summary")
    @classmethod
    def _summary(cls, value: str) -> str:
        return _line(value)

    @field_validator("key_takeaways")
    @classmethod
    def _takeaways(cls, items: list[str]) -> list[str]:
        if any(len(i) > 600 for i in items):
            raise ValueError("A takeaway is too long.")
        return [t for t in (_line(i) for i in items) if t]


def _text_block(text: str | None) -> str | None:
    """Keeps line breaks (code and maths need them), trims trailing space and blank edges."""
    if not text or not text.strip():
        return None
    return "\n".join(line.rstrip() for line in text.strip("\n").splitlines()) or None


def apply_edit(old: dict, edit: EditedNotes) -> dict:
    """The stored notes JSON with the edited fields replaced. Everything else is kept."""
    sections = []
    for section in edit.sections:
        ai = section.ai
        code, language = clean_code(ai.code_snippet, ai.code_language)
        sections.append(
            {
                "heading": section.heading,
                "start_sec": section.start_sec,
                "end_sec": max(section.end_sec, section.start_sec),
                "points": section.points,
                "ai": {
                    "extra_points": ai.extra_points,
                    "simple_example": _line(ai.simple_example),
                    "practical_example": _line(ai.practical_example),
                    "code_snippet": code,
                    "code_language": language,
                    "math_example": _text_block(ai.math_example),
                    "diagram_mermaid": clean_diagram(ai.diagram_mermaid),
                },
            }
        )
    return {
        **old,
        "title": edit.title,
        "summary": edit.summary,
        "sections": sections,
        "key_takeaways": edit.key_takeaways,
        "edited": True,
    }
