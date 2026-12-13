"""LLM interface. Swap providers by implementing `LLM` and registering in `get_llm`."""
from __future__ import annotations

from typing import Protocol


class LLMUnavailable(Exception):
    pass


class LLM(Protocol):
    name: str

    def text(self, system: str, prompt: str, max_tokens: int = 4000) -> str: ...

    def json(self, system: str, prompt: str, schema: dict, max_tokens: int = 4000) -> dict: ...


class NullLLM:
    """Used when no LLM is configured. Callers fall back to rules."""
    name = "none"

    def text(self, system, prompt, max_tokens=4000):
        raise LLMUnavailable("No LLM configured")

    def json(self, system, prompt, schema, max_tokens=4000):
        raise LLMUnavailable("No LLM configured")


_instance = None


def get_llm():
    global _instance
    if _instance is None:
        from ..config import settings
        if settings.llm_provider == "claude":
            from .claude import ClaudeLLM
            try:
                _instance = ClaudeLLM(settings.llm_model)
            except Exception:
                _instance = NullLLM()
        else:
            _instance = NullLLM()
    return _instance


def set_llm(llm) -> None:
    """For tests and for switching providers at runtime."""
    global _instance
    _instance = llm
