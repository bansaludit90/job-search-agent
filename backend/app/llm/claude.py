"""Claude adapter (Anthropic Python SDK).

Credentials: an API key stored in the keychain via the Connections screen, or
whatever the SDK finds itself (ANTHROPIC_API_KEY, or `ant auth login`).
"""
from __future__ import annotations

import json

import anthropic

from .. import crypto
from .base import LLMUnavailable


class ClaudeLLM:
    name = "claude"

    def __init__(self, model: str):
        self.model = model
        key = crypto.get_secret("anthropic-api-key")
        self.client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()

    def _create(self, system: str, prompt: str, max_tokens: int, output_config: dict):
        try:
            resp = self.client.beta.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config=output_config,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as e:
            raise LLMUnavailable("Claude API key missing or invalid") from e
        except anthropic.RateLimitError as e:
            raise LLMUnavailable("Claude rate limit reached; will retry later") from e
        except anthropic.APIConnectionError as e:
            raise LLMUnavailable("Could not reach the Claude API") from e
        except anthropic.APIStatusError as e:
            raise LLMUnavailable(f"Claude API error {e.status_code}") from e
        if resp.stop_reason == "refusal":
            raise LLMUnavailable("Claude declined this request")
        return next((b.text for b in resp.content if b.type == "text"), "")

    def text(self, system: str, prompt: str, max_tokens: int = 4000) -> str:
        return self._create(system, prompt, max_tokens, {"effort": "medium"})

    def json(self, system: str, prompt: str, schema: dict, max_tokens: int = 4000) -> dict:
        out = self._create(system, prompt, max_tokens,
                           {"effort": "low", "format": {"type": "json_schema", "schema": schema}})
        return json.loads(out)
