"""
LLM abstraction layer.
Supports: openai, anthropic, ollama (via OpenAI-compatible API).
"""
from __future__ import annotations
import logging
import time
from core.telemetry import record_llm_call
from typing import Any, Optional

from config.settings import settings

logger = logging.getLogger(__name__)


class LLMClient:
    """
    Thin wrapper around LLM providers.
    All prompts pass through this single interface to ensure
    consistent token counting and provider switching.
    """

    def __init__(self):
        self.provider = settings.llm_provider.lower()
        self.model = settings.llm_model
        self._client = self._build_client()

    def _build_client(self) -> Any:
        if self.provider == "openai":
            from openai import OpenAI
            return OpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url, timeout=settings.llm_timeout_seconds, max_retries=0)
        elif self.provider == "anthropic":
            from anthropic import Anthropic
            return Anthropic(api_key=settings.llm_api_key, base_url=settings.llm_base_url, timeout=settings.llm_timeout_seconds, max_retries=0)
        elif self.provider == "ollama":
            from openai import OpenAI
            return OpenAI(
                base_url=settings.llm_base_url or settings.ollama_base_url.rstrip("/") + "/v1",
                timeout=settings.llm_timeout_seconds,
                max_retries=0,
                api_key="ollama",
            )
        else:
            raise ValueError(f"Unsupported LLM provider: {self.provider!r}")

    @staticmethod
    def _strip_thinking_tags(text: str) -> str:
        """
        Remove <think>...</think> reasoning blocks that deepseek-r1 and
        other reasoning models emit before the actual answer.
        We strip them so JSON parsing is not broken.
        """
        import re
        # Remove <think>...</think> blocks (including multiline)
        cleaned = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
        return cleaned.strip()

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        response_schema: Optional[dict] = None,
    ) -> tuple[str, dict]:
        """
        Call the LLM and return (response_text, usage_dict).
        usage_dict contains prompt_tokens, completion_tokens, total_tokens.
        """
        call_start = time.perf_counter()
        try:
            if self.provider in ("openai", "ollama"):
                response = self._client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format=({"type": "json_schema", "json_schema": {"name": "structured_response", "strict": True, "schema": response_schema}}
                                     if response_schema and self.provider == "ollama" else {"type": "json_object"}),
                )
                text = response.choices[0].message.content or ""
                # Strip reasoning traces from models like deepseek-r1
                text = self._strip_thinking_tags(text)
                usage = {}
                if response.usage:
                    usage = {
                        "prompt_tokens": response.usage.prompt_tokens,
                        "completion_tokens": response.usage.completion_tokens,
                        "total_tokens": response.usage.total_tokens,
                    }
                record_llm_call(self.provider, self.model, (time.perf_counter() - call_start) * 1000, usage)
                return text, usage

            elif self.provider == "anthropic":
                response = self._client.messages.create(
                    model=self.model,
                    system=system_prompt,
                    messages=[{"role": "user", "content": user_prompt}],
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                text = response.content[0].text if response.content else ""
                usage = {
                    "prompt_tokens": response.usage.input_tokens,
                    "completion_tokens": response.usage.output_tokens,
                    "total_tokens": response.usage.input_tokens + response.usage.output_tokens,
                }
                record_llm_call(self.provider, self.model, (time.perf_counter() - call_start) * 1000, usage)
                return text, usage

        except Exception as exc:
            record_llm_call(self.provider, self.model, (time.perf_counter() - call_start) * 1000, error=str(exc))
            logger.error("LLM call failed: %s", exc)
            raise

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        response_schema: Optional[dict] = None,
    ) -> tuple[dict, dict]:
        """
        Call the LLM expecting a JSON response.
        Returns (parsed_dict, usage_dict).
        Raises ValueError if JSON cannot be parsed.
        """
        from localization.json_response import extract_json_object

        text, usage = self.complete(
            system_prompt, user_prompt + "\n\nReturn ONLY a valid JSON object, no markdown.",
            temperature=temperature, max_tokens=max_tokens, response_schema=response_schema,
        )
        parsed = extract_json_object(text)
        if parsed is None:
            raise ValueError("Model response was not a complete valid JSON object.")
        return parsed, usage


# Singleton
_client: Optional[LLMClient] = None


def get_llm_client() -> LLMClient:
    global _client
    if _client is None:
        _client = LLMClient()
    return _client
