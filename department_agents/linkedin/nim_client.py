"""NVIDIA NIM API Client for the LinkedIn Department.
Wraps the OpenAI-compatible chat completions endpoint with automatic model fallback,
reasoning token extraction, and retry resilience.
"""

import logging
import time
from dataclasses import dataclass, field

import requests

from .config import LinkedInConfig, config

logger = logging.getLogger("departments.linkedin.nim")


@dataclass
class NIMResponse:
    content: str
    reasoning: str | None = None
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    raw: dict = field(default_factory=dict)
    success: bool = True
    error: str | None = None


class NIMClient:
    """Synchronous client for NVIDIA NIM API."""

    def __init__(self, cfg: LinkedInConfig | None = None):
        self.cfg = cfg or config

    def _get_headers(self) -> dict[str, str]:
        if not self.cfg.api_key:
            raise ValueError(
                "NVIDIA_NIM_API_KEY is not set. Please add it to .env or environment."
            )
        return {
            "Authorization": f"Bearer {self.cfg.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "JARVIS-OS-LinkedIn-Department/1.0",
        }

    def generate(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        top_p: float = 0.95,
        system_prompt: str | None = None,
    ) -> NIMResponse:
        """Generate a chat completion using NVIDIA NIM with automatic model fallback."""
        target_model = model or self.cfg.model_primary
        if not self.cfg.api_key:
            return NIMResponse(
                content="",
                model=target_model,
                success=False,
                error="NVIDIA_NIM_API_KEY is not set. Please add it to .env or environment.",
            )
        candidate_models = dict.fromkeys(
            (target_model, self.cfg.model_deep_reasoning, self.cfg.model_flagship)
        )

        full_messages = []
        if system_prompt:
            full_messages.append({"role": "system", "content": system_prompt})
        full_messages.extend(messages)

        last_error = None

        for current_model in candidate_models:
            for attempt in range(1, self.cfg.max_retries + 1):
                try:
                    payload: dict[str, str | int | float | list[dict[str, str]]] = {
                        "model": current_model,
                        "messages": full_messages,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                        "top_p": top_p,
                    }
                    url = f"{self.cfg.base_url.rstrip('/')}/chat/completions"

                    resp = requests.post(
                        url,
                        headers=self._get_headers(),
                        json=payload,
                        timeout=self.cfg.timeout_seconds,
                        allow_redirects=False,
                    )

                    if resp.status_code == 200:
                        data = resp.json()
                        choices = data.get("choices") or [{}]
                        choice = choices[0] if isinstance(choices[0], dict) else {}
                        message_obj = choice.get("message", {})
                        content = message_obj.get("content") or ""
                        reasoning = message_obj.get("reasoning_content")

                        # If content is empty because reasoning tokens consumed all max_tokens,
                        # fall back to reasoning content if available
                        if not content and reasoning:
                            content = reasoning

                        usage = data.get("usage", {})
                        return NIMResponse(
                            content=content.strip(),
                            reasoning=reasoning,
                            model=current_model,
                            prompt_tokens=usage.get("prompt_tokens", 0),
                            completion_tokens=usage.get("completion_tokens", 0),
                            total_tokens=usage.get("total_tokens", 0),
                            raw=data,
                            success=True,
                        )

                    # Non-200 status code
                    if resp.status_code in (401, 403):
                        return NIMResponse(content="", model=current_model, success=False,
                                           error=f"NVIDIA NIM rejected access (HTTP {resp.status_code}).")
                    last_error = f"HTTP {resp.status_code} ({current_model}): request failed (response body redacted)"
                    logger.warning("NIM call attempt %d failed: %s", attempt, last_error)

                    if resp.status_code in (400, 404, 410):
                        # Client / Model error, skip retrying this specific model
                        break

                    time.sleep(1.0 * attempt)

                except requests.RequestException as e:
                    last_error = f"RequestException ({current_model}): {e!s}"
                    logger.warning("NIM call attempt %d error: %s", attempt, last_error)
                    time.sleep(1.5 * attempt)

            logger.info("Falling back from %s to next candidate...", current_model)

        return NIMResponse(
            content="",
            model=target_model,
            success=False,
            error=last_error or "All NIM candidate models failed.",
        )


# Global default client
nim_client = NIMClient()
