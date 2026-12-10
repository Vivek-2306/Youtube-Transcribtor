import sys
import types

import pytest

from app import audio, jobs, youtube
from app.config import get_settings
from app.errors import AppError


def fake_yt_dlp(monkeypatch, duration=60, files=("abcdefghijk.m4a",), error=None):
    seen = {"downloads": 0}

    class YoutubeDL:
        def __init__(self, options):
            seen["options"] = options
            self.folder = options["outtmpl"].rsplit("/", 1)[0]

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download):
            seen["url"] = url
            if error:
                raise error
            if download:
                seen["downloads"] += 1
                for name in files:
                    open(f"{self.folder}/{name}", "wb").close()
            return {"duration": duration}

    monkeypatch.setitem(sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=YoutubeDL))
    return seen


class Piece:
    def __init__(self, start, end, text):
        self.start, self.end, self.text = start, end, text


class FakeModel:
    def __init__(self, pieces):
        self.pieces = pieces

    def transcribe(self, path, **options):
        assert path.endswith(".m4a") and options["vad_filter"]
        return iter(self.pieces), types.SimpleNamespace(language="en")


@pytest.fixture
def settings(monkeypatch):
    current = get_settings()
    monkeypatch.setattr(current, "audio_max_seconds", 600)
    return current


def test_transcribe_returns_flagged_segments(monkeypatch, settings):
    seen = fake_yt_dlp(monkeypatch)
    pieces = [Piece(0.0, 2.5, " Hello   world "), Piece(2.5, 4.0, "  "), Piece(4.0, 6.0, "Second")]
    monkeypatch.setattr(audio, "_load_model", lambda name: FakeModel(pieces))
    result = audio.transcribe("abcdefghijk")
    assert result.segments == [
        {"start": 0.0, "duration": 2.5, "text": "Hello world"},
        {"start": 4.0, "duration": 2.0, "text": "Second"},
    ]
    assert result.language == "en" and result.is_auto_generated and result.from_audio
    assert seen["url"] == "https://www.youtube.com/watch?v=abcdefghijk"
    assert seen["options"]["noplaylist"] is True


def test_too_long_video_is_refused_before_downloading(monkeypatch, settings):
    seen = fake_yt_dlp(monkeypatch, duration=9999)
    monkeypatch.setattr(audio, "_load_model", lambda name: FakeModel([]))
    with pytest.raises(AppError) as error:
        audio.transcribe("abcdefghijk")
    assert error.value.code == "video_too_long" and seen["downloads"] == 0


@pytest.mark.parametrize(
    "pieces,files,error",
    [
        ([], ("abcdefghijk.m4a",), None),  # no speech found
        ([Piece(0, 1, "x")], (), None),  # nothing was downloaded
        ([Piece(0, 1, "x")], ("abcdefghijk.m4a",), RuntimeError("HTTP 403")),
    ],
)
def test_failures_become_transcription_failed(monkeypatch, settings, pieces, files, error):
    fake_yt_dlp(monkeypatch, files=files, error=error)
    monkeypatch.setattr(audio, "_load_model", lambda name: FakeModel(pieces))
    with pytest.raises(AppError) as raised:
        audio.transcribe("abcdefghijk")
    assert raised.value.code == "transcription_failed"


def test_missing_library_is_reported(monkeypatch):
    monkeypatch.setattr(audio, "_model", None)
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # makes the import fail
    with pytest.raises(AppError) as error:
        audio._load_model("base")
    assert error.value.code == "transcription_unavailable"


# --- how the job uses it ---------------------------------------------------


def blocked(video_id):
    raise AppError("no_captions")


def audio_result(video_id):
    return youtube.FetchedTranscript(
        [{"start": 0.0, "duration": 2.0, "text": "spoken"}], "en", True, True
    )


@pytest.fixture
def job_env(monkeypatch):
    stages = []
    monkeypatch.setattr(jobs, "_update", lambda job_id, **values: stages.append(values))
    monkeypatch.setattr(youtube, "fetch_transcript", blocked)
    return stages


def test_job_does_not_use_audio_when_disabled(monkeypatch, job_env):
    monkeypatch.setattr(get_settings(), "audio_fallback", False)
    monkeypatch.setattr(audio, "transcribe", lambda v: pytest.fail("audio fallback is off"))
    with pytest.raises(AppError) as error:
        jobs._fetch_transcript("job", "abcdefghijk")
    assert error.value.code == "no_captions"


def test_job_falls_back_to_audio_when_enabled(monkeypatch, job_env):
    monkeypatch.setattr(get_settings(), "audio_fallback", True)
    monkeypatch.setattr(audio, "transcribe", audio_result)
    assert jobs._fetch_transcript("job", "abcdefghijk").from_audio
    assert {"stage": "transcribing"} in job_env


@pytest.mark.parametrize("code", ["video_unavailable", "age_restricted"])
def test_audio_is_not_tried_when_the_video_cannot_be_read_at_all(monkeypatch, job_env, code):
    def refuse(video_id):
        raise AppError(code)

    monkeypatch.setattr(get_settings(), "audio_fallback", True)
    monkeypatch.setattr(youtube, "fetch_transcript", refuse)
    monkeypatch.setattr(audio, "transcribe", lambda v: pytest.fail("not worth trying"))
    with pytest.raises(AppError) as error:
        jobs._fetch_transcript("job", "abcdefghijk")
    assert error.value.code == code


def test_failed_audio_keeps_the_original_reason_except_too_long(monkeypatch, job_env):
    monkeypatch.setattr(get_settings(), "audio_fallback", True)

    def fail(code):
        def run(video_id):
            raise AppError(code)

        return run

    monkeypatch.setattr(audio, "transcribe", fail("transcription_failed"))
    with pytest.raises(AppError) as error:
        jobs._fetch_transcript("job", "abcdefghijk")
    assert error.value.code == "no_captions"

    monkeypatch.setattr(audio, "transcribe", fail("video_too_long"))
    with pytest.raises(AppError) as error:
        jobs._fetch_transcript("job", "abcdefghijk")
    assert error.value.code == "video_too_long"
