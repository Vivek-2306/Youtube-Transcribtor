"""Link to Markdown on the command line: python -m app.cli <url> [-o notes.md]"""

import argparse
import sys
from pathlib import Path

from . import youtube
from .errors import AppError
from .export import to_markdown
from .llm import get_llm
from .pipeline.notes import generate_notes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--transcript-only", action="store_true", help="check caption access only")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        video_id = youtube.extract_video_id(args.url)
        transcript = youtube.fetch_transcript(video_id)
        if args.transcript_only:
            print(f"OK: {len(transcript.segments)} segments, language {transcript.language}")
            return 0
        metadata = youtube.fetch_metadata(video_id)
        llm = get_llm()
        notes = generate_notes(
            llm,
            transcript.segments,
            True,
            metadata["title"],
            on_stage=lambda stage: print(f"... {stage}", file=sys.stderr),
        )
    except AppError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return 1
    meta = {
        "youtube_id": video_id,
        "channel": metadata["channel"],
        "has_timestamps": True,
        "is_auto_generated": transcript.is_auto_generated,
    }
    markdown = to_markdown(notes, meta)
    if args.output:
        args.output.write_text(markdown, encoding="utf-8")
    else:
        print(markdown)
    print(f"Tokens: {llm.input_tokens} in, {llm.output_tokens} out", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
