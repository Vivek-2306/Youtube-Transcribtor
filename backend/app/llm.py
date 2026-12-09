"""LLM provider interface and the Claude implementation."""

import logging
import threading
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from .config import get_settings
from .errors import AppError

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

MAX_RETRIES = 5


class LLM(Protocol):
    model: str
    input_tokens: int
    output_tokens: int

    def generate(self, system: str, user: str, schema: type[T]) -> T: ...


class ClaudeLLM:
    def __init__(self, api_key: str, model: str, effort: str):
        import anthropic

        self._anthropic = anthropic
        # The SDK retries timeouts, connection errors, 429 and 5xx (including 529 overloaded) with
        # exponential backoff, and honours Retry-After. Five retries ride out a short outage.
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=MAX_RETRIES, timeout=600)
        self.model = model
        self.effort = effort
        self.input_tokens = 0
        self.output_tokens = 0
        self._lock = threading.Lock()

    def generate(self, system: str, user: str, schema: type[T]) -> T:
        anthropic = self._anthropic
        transient = (
            anthropic.RateLimitError,
            anthropic.InternalServerError,
            anthropic.APIConnectionError,
        )
        problem: Exception | str = ""
        for _ in range(3):  # first try plus two retries for invalid output
            try:
                with self._client.beta.messages.stream(
                    model=self.model,
                    max_tokens=32000,
                    system=system,
                    messages=[{"role": "user", "content": user}],
                    thinking={"type": "adaptive"},
                    output_config={"effort": self.effort},
                    output_format=schema,
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                ) as stream:
                    message = stream.get_final_message()
            except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
                raise AppError("llm_auth") from exc
            except (anthropic.BadRequestError, anthropic.NotFoundError) as exc:
                raise AppError("llm_failed", f"The AI request was rejected: {exc.message}") from exc
            except transient as exc:
                # Still failing after the SDK's own retries: busy or unreachable, worth a manual retry.
                raise AppError("llm_busy") from exc
            except anthropic.APIError as exc:
                raise AppError("llm_failed") from exc
            except ValidationError as exc:
                problem = exc
                continue
            with self._lock:
                self.input_tokens += message.usage.input_tokens
                self.output_tokens += message.usage.output_tokens
            if message.stop_reason == "refusal":
                raise AppError("llm_failed", "The AI declined to write notes for this video.")
            parsed = next(
                (b.parsed_output for b in message.content if b.type == "text" and b.parsed_output),
                None,
            )
            if message.stop_reason != "max_tokens" and parsed is not None:
                return parsed
            problem = f"stop_reason={message.stop_reason}"
        log.warning("Invalid LLM output: %s", problem)
        raise AppError("llm_failed")


def get_llm() -> LLM:
    settings = get_settings()
    if settings.llm_provider == "demo":
        from .demo_llm import DemoLLM

        return DemoLLM()
    if not settings.anthropic_api_key:
        raise AppError("llm_not_configured")
    return ClaudeLLM(settings.anthropic_api_key, settings.llm_model, settings.llm_effort)


def active_model() -> str:
    settings = get_settings()
    return "demo" if settings.llm_provider == "demo" else settings.llm_model
