from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    # Real environment variables win over the .env file.
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", extra="ignore")

    anthropic_api_key: str = ""
    llm_provider: str = "anthropic"  # "anthropic" or "demo" (no key, placeholder notes)
    llm_model: str = "claude-sonnet-5-5"
    llm_effort: str = "medium"

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data.db').as_posix()}"
    queue_backend: str = "inline"  # "inline" (threads) or "dramatiq" (needs Redis)
    redis_url: str = "redis://localhost:6379/0"

    max_video_seconds: int = 3 * 60 * 60
    max_playlist_videos: int = 25
    rate_limit_per_hour: int = 20
    mermaid_js: str = ""

    # Videos without captions: download the audio and transcribe it here (see audio.py).
    audio_fallback: bool = False
    whisper_model: str = "base"  # tiny, base, small, medium: bigger is slower and more accurate
    audio_max_seconds: int = 60 * 60

    # Optional proxy for transcript requests, for hosts YouTube blocks.
    transcript_proxy: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
