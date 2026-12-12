"""Optional OpenAI-compatible LLM client.

The product works fully without an API key. Every call returns ``None`` on
failure so callers can fall back to deterministic behaviour; nothing here is
allowed to become verification evidence on its own.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from ..config import settings

logger = logging.getLogger("intentlock.llm")

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class LLMResult:
    def __init__(self, data: dict[str, Any] | None, error: str = "", model: str = ""):
        self.data = data
        self.error = error
        self.model = model

    @property
    def ok(self) -> bool:
        return self.data is not None


def _extract_json(content: str) -> dict[str, Any] | None:
    if not content:
        return None
    cleaned = _FENCE_RE.sub("", content).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(cleaned[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


async def chat_json(
    system_prompt: str,
    user_prompt: str,
    *,
    temperature: float = 0.1,
    max_tokens: int = 1400,
) -> LLMResult:
    if not settings.llm_configured:
        return LLMResult(None, "LLM is not configured")

    payload = {
        "model": settings.llm_model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    url = f"{settings.llm_base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=settings.llm_timeout_seconds) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            body = response.json()
        content = body["choices"][0]["message"]["content"]
        data = _extract_json(content)
        if data is None:
            return LLMResult(None, "LLM response was not valid JSON", settings.llm_model)
        return LLMResult(data, "", settings.llm_model)
    except httpx.HTTPStatusError as exc:
        logger.warning("LLM HTTP error: %s", exc.response.status_code)
        return LLMResult(None, f"LLM returned HTTP {exc.response.status_code}", settings.llm_model)
    except httpx.HTTPError as exc:
        logger.warning("LLM transport error: %s", exc.__class__.__name__)
        return LLMResult(None, "LLM request failed", settings.llm_model)
    except (KeyError, IndexError, TypeError, ValueError):
        logger.warning("Unexpected LLM response shape")
        return LLMResult(None, "Unexpected LLM response shape", settings.llm_model)
