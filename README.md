# YouTube Transcriptor

Paste a YouTube link and get structured notes with timestamp links, clearly labelled AI
explanations, examples and diagrams. Download as Markdown, Word or PDF.

## Run it locally (Windows)

```powershell
.\setup.ps1            # once
notepad .env           # add ANTHROPIC_API_KEY
.\start.ps1            # open http://localhost:8765
```

No key yet? `.\start.ps1 -Demo` runs the whole app with placeholder notes.
Local mode uses SQLite and runs jobs inside the API process, so nothing else is needed.

## Run with Docker (PostgreSQL, Redis, separate worker)

```powershell
Copy-Item .env.example .env   # only if .env does not exist; add the key
docker compose up --build     # open http://localhost:8765
```

## Develop

```powershell
cd backend;  .venv\Scripts\python -m uvicorn app.main:app --port 8765
cd frontend; npm run dev      # http://localhost:5173, proxies /api
```

Checks:

```powershell
cd backend;  .venv\Scripts\python -m pytest; .venv\Scripts\ruff check .
cd frontend; npm run lint; npm test; npm run build
```

Command line only: `cd backend; .venv\Scripts\python -m app.cli <url> -o notes.md`
(`--transcript-only` just checks that captions can be fetched).

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/notes` | `{url, transcript?, force?}`, returns `job_id` |
| GET | `/api/jobs/{id}` | Status, stage, error, `retryable`, `notes_id` |
| POST | `/api/jobs/{id}/retry` | Run a failed job again (only for errors that can succeed on a retry) |
| GET | `/api/notes?q=&limit=&offset=` | One page of notes, `{total, items}`; `q` matches title or channel |
| GET / PUT / DELETE | `/api/notes/{id}` | Read, save edits to, or delete notes |
| GET | `/api/notes/{id}/export?format=md\|docx\|pdf` | Download |
| POST | `/api/notes/{id}/ask` | `{question, history?}`, answers from the transcript: `{covered, from_video, ai_context, citations}` |
| POST | `/api/playlists` | `{url}`, queues notes for each video, returns `batch_id` |
| GET | `/api/batches/{id}` | Per-video status of a playlist run |
| GET | `/api/batches/{id}/export?format=md` | All finished notes of a playlist as one Markdown file |
| GET | `/api/health` | Model and whether a key is set |

## Differences from the technical design

- Word files are built with `python-docx`, not Pandoc, and diagrams are drawn by the same
  Chromium used for PDFs, not mermaid-cli. Two fewer system installs.
- SQLite and an in-process queue are the local default; PostgreSQL and Dramatiq run in Docker.
- Topic outlining and note writing are one call per 10-minute chunk.
- Added: code and maths examples in the AI explanation, editing notes, optional audio transcription for videos without captions (`AUDIO_FALLBACK`), questions about a video, playlists (via `yt-dlp`, listing only, up to `MAX_PLAYLIST_VIDEOS`), pasted transcripts, non-English captions (notes are in English), recent notes,
  regenerate, delete, demo mode.

## Videos without captions

Off by default. Install the extra packages and turn it on, and a video with no usable captions is
downloaded as audio and transcribed on your machine with faster-whisper (no extra API key):

```powershell
cd backend; .venv\Scripts\python -m pip install -r requirements-audio.txt
# in .env: AUDIO_FALLBACK=true   (WHISPER_MODEL=base, AUDIO_MAX_SECONDS=3600)
```

The first run downloads the model. Speech recognition makes mistakes, so these notes carry the same
warning as auto-generated captions. Music with no speech produces no transcript.

## Limits

There is no login: keep it on your own machine. Videos need captions (or a pasted transcript),
on-screen content is not read, and YouTube's terms restrict automated access, so review them
before any public use.
