"""LLM client (Anthropic Messages API). Optional: without a key every agent uses a rule-based fallback."""
import json
import re
from typing import Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from .config import Settings

T = TypeVar("T", bound=BaseModel)

SYSTEM_PROMPT = (
    "You are part of a corporate travel-planning system. Use ONLY the facts you are given. "
    "Never invent prices, availability, policy rules or places. If a fact is missing, say it is missing."
)


class LLMError(Exception):
    pass


class LLMClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    @property
    def enabled(self) -> bool:
        return bool(self.settings.anthropic_api_key)

    @property
    def mode(self) -> str:
        return f"anthropic:{self.settings.anthropic_model}" if self.enabled else "offline-rules"

    def text(self, prompt: str, system: str = SYSTEM_PROMPT, max_tokens: int = 700) -> str:
        if not self.enabled:
            raise LLMError("no ANTHROPIC_API_KEY configured")
        try:
            response = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": self.settings.anthropic_api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": self.settings.anthropic_model,
                    "max_tokens": max_tokens,
                    "system": system,
                    "messages": [{"role": "user", "content": prompt}],
                },
                timeout=30,
            )
            response.raise_for_status()
            return response.json()["content"][0]["text"].strip()
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"LLM request failed: {exc}") from exc

    def json(self, prompt: str, model_cls: Type[T], system: str = SYSTEM_PROMPT) -> T:
        """Ask for JSON and validate it. One automatic repair attempt if the shape is wrong."""
        schema = json.dumps(model_cls.model_json_schema())
        ask = f"{prompt}\n\nReply with ONLY a JSON object matching this JSON schema:\n{schema}"
        last_error = ""
        for _ in range(2):
            raw = self.text(ask + (f"\n\nYour previous reply was invalid: {last_error}" if last_error else ""), system)
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            try:
                return model_cls.model_validate_json(match.group(0) if match else raw)
            except ValidationError as exc:
                last_error = str(exc.errors()[0]["msg"])
        raise LLMError(f"LLM returned invalid JSON: {last_error}")
