# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Setup, run, test and lint commands are in `README.md`. Single tests:

- Backend (from `backend/`): `.venv\Scripts\python -m pytest tests/test_api.py -k exports`
- Frontend (from `frontend/`): `npx vitest run src/util.test.ts`

Backend tests run in demo mode on a temporary SQLite file and need Chromium and
`frontend/node_modules` (for Mermaid). Do not use uvicorn `--reload` on Windows: Playwright
needs an event loop that can start subprocesses.

## Architecture

Request flow: `main.py` creates a `Job` -> `queue.py` (thread pool, or Dramatiq via `worker.py`)
-> `jobs.py` fetches the transcript and runs `pipeline/notes.py` -> the UI polls the job.

- The notes JSON in `Notes.content` is the single source for the UI and all three exports. A
  shape change touches `pipeline/`, `export.py` (three builders) and `frontend/src/api.ts`.
- All LLM calls go through `LLM.generate(system, user, schema)` with schemas from
  `pipeline/schemas.py`. A new schema also needs a branch in `demo_llm.py`.
- Questions (`POST /api/notes/{id}/ask`) use the stored transcript via `Notes.transcript_id`, the `ASK`
  prompt and the `Answer` schema. They are never cached and do not need a `PROMPT_VERSION` bump.
  Video facts (`from_video`, cited times) stay separate from `ai_context`.
- Playlists: `playlist.py` lists videos with yt-dlp from a URL built from the validated id; a `Batch`
  row holds one job per video, and rate-limited videos are skipped, not failed.
- Bump `PROMPT_VERSION` when prompts change; it is part of the cache key. Pasted-transcript
  notes are never served from cache.
- The AI block per section is `extra_points`, two examples, `code_snippet` + `code_language`,
  `math_example` and `diagram_mermaid`. Notes saved before a key existed lack it, so read it through
  `export.ai_of()`. Code fences in Markdown must be longer than any backtick run in the code.
- Users can edit notes (`PUT /api/notes/{id}`, `notes_edit.py`); edited text is validated and escaped like
  generated text, and the notes get `edited: true`.
- `AUDIO_FALLBACK` (`audio.py`) transcribes with faster-whisper when captions fail; the transcript has
  `source="audio"` and counts as auto-generated.
- Source points and AI additions come from separate prompts and stay in separate fields.
- Transcript and model text are untrusted: escape them in every export, keep Mermaid in strict
  mode, and keep the renderer's network blocked.
- Schema changes need a new Alembic revision in `backend/alembic/versions/`; the API applies
  migrations on startup, for both SQLite and PostgreSQL.
- Settings come from the root `.env` (`config.py`).
