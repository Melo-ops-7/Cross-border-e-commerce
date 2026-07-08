"""Unified LLM client with OpenAI-compatible / Anthropic support and safe fallback.

Strict Platform Principle:
- LLM is used ONLY for intent parsing, general Q&A, structured report prose,
  and natural-language explanation of ALREADY COMPUTED deterministic results.
- LLM NEVER alters numbers, recalculates replenishment/profit/metrics, or
  bypasses the Control Plane.
"""

from __future__ import annotations

import os
from typing import Optional

import httpx

from ecom_agent.shared.config import PlatformSettings, settings as default_settings


class LLMClient:
    """Provider-agnostic LLM gateway with automatic deterministic fallback."""

    def __init__(self, config: Optional[PlatformSettings] = None, allow_in_tests: bool = False) -> None:
        self._config = config or default_settings
        self._allow_in_tests = allow_in_tests

    @property
    def is_configured(self) -> bool:
        if os.getenv("PYTEST_CURRENT_TEST") and not self._allow_in_tests:
            return False
        if self._config.llm_provider == "anthropic":
            return bool(self._config.anthropic_api_key)
        return bool(self._config.openai_api_key)

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.3,
        fallback_text: str = "",
    ) -> tuple[str, str]:
        """Return (text, mode) where mode is 'llm' or 'deterministic_fallback'."""
        if not self.is_configured:
            return fallback_text, "deterministic_fallback"

        try:
            if self._config.llm_provider == "anthropic" and self._config.anthropic_api_key:
                return self._call_anthropic(system_prompt, user_prompt, temperature), "llm"
            return self._call_openai_compatible(system_prompt, user_prompt, temperature), "llm"
        except Exception:
            # Section 11.3: Hide internal errors/stack traces and gracefully degrade
            return fallback_text, "deterministic_fallback"

    def _call_openai_compatible(
        self, system_prompt: str, user_prompt: str, temperature: float
    ) -> str:
        url = f"{self._config.openai_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._config.openai_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self._config.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
        }
        with httpx.Client(timeout=25.0) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return str(data["choices"][0]["message"]["content"]).strip()

    def _call_anthropic(
        self, system_prompt: str, user_prompt: str, temperature: float
    ) -> str:
        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": self._config.anthropic_api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self._config.llm_model or "claude-3-5-sonnet-latest",
            "max_tokens": 1200,
            "temperature": temperature,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        with httpx.Client(timeout=25.0) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            blocks = data.get("content", [])
            return "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
