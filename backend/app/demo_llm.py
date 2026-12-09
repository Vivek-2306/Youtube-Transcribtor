"""Offline stand-in so the whole app can be tried without an API key."""

import re

from .pipeline import schemas as s

LINE = re.compile(r"^\[(\d+)\] (.*)$", re.M)


class DemoLLM:
    model = "demo"
    input_tokens = 0
    output_tokens = 0

    def generate(self, system: str, user: str, schema):
        if schema is s.DraftSections:
            lines = [(int(t), text) for t, text in LINE.findall(user)]
            size = max(1, -(-len(lines) // 3))
            groups = [lines[i : i + size] for i in range(0, len(lines), size)]
            return s.DraftSections(
                sections=[
                    s.DraftSection(
                        heading=f"[Demo] Part {n}",
                        start_sec=g[0][0],
                        end_sec=g[-1][0],
                        points=[text for _, text in g[:4]],
                    )
                    for n, g in enumerate(groups, 1)
                ]
            )
        if schema is s.Verification:
            return s.Verification(verdicts=[])
        if schema is s.Overview:
            return s.Overview(
                title="[Demo] Notes",
                summary="Demo mode: these notes are copied from the transcript, not written by AI.",
                key_takeaways=["Set ANTHROPIC_API_KEY and LLM_PROVIDER=anthropic for real notes."],
            )
        if schema is s.Enrichment:
            indexes = [int(i) for i in re.findall(r'<section index="(\d+)"', user)]
            return s.Enrichment(
                items=[
                    s.SectionExtra(
                        index=i,
                        extra_points=["Demo extra point."],
                        simple_example="Demo simple example.",
                        practical_example="Demo practical example.",
                        code_language="python" if i == 1 else "",
                        code_snippet="def greet(name):\n    return f'Hello, {name}'" if i == 1 else None,
                        math_example="Solve 2x + 3 = 11\n2x = 11 - 3 = 8\nx = 8 / 2\nAnswer: x = 4"
                        if i == 2
                        else None,
                        diagram_mermaid="flowchart LR\n  A[Video] --> B[Transcript] --> C[Notes]"
                        if i == 0
                        else None,
                    )
                    for i in indexes
                ]
            )
        if schema is s.Answer:
            lines = [int(t) for t, _ in LINE.findall(user)]
            return s.Answer(
                covered=True,
                from_video="Demo mode: answers are placeholders, not written by AI.",
                ai_context="",
                citations=lines[:1],
            )
        if schema is s.DiagramFix:
            return s.DiagramFix(diagram_mermaid=None)
        raise ValueError(f"Unknown schema {schema}")
