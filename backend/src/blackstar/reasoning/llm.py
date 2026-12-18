"""LLM adapter (OpenAI or any OpenAI-compatible gateway). JSON-only outputs.

The LLM writes arguments; it never sets confidence numbers that reach the risk
layer — those are computed deterministically from evidence (see reasoning/scoring.py).
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass

from ..config import get_settings
from ..schemas import ProviderState, ProviderStatus, utcnow

log = logging.getLogger("blackstar.llm")


@dataclass
class LLMResult:
    data: dict | None
    model: str | None
    error: str | None
    ms: float


class LLM:
    def __init__(self):
        self.s = get_settings()
        self._client = None
        self._last_error: str | None = None
        self._last_ok = None

    @property
    def configured(self) -> bool:
        return bool(self.s.openai_api_key)

    def client(self):
        if self._client is None:
            from openai import AsyncOpenAI
            kw = {"api_key": self.s.openai_api_key}
            if self.s.openai_base_url:
                kw["base_url"] = self.s.openai_base_url
            self._client = AsyncOpenAI(**kw, max_retries=2, timeout=60)
        return self._client

    async def json(self, system: str, user: str, max_tokens: int = 1200) -> LLMResult:
        if not self.configured:
            return LLMResult(None, None, "OPENAI_API_KEY not configured", 0)
        t0 = time.perf_counter()
        try:
            r = await self.client().chat.completions.create(
                model=self.s.openai_model,
                messages=[{"role": "system", "content": system + "\nRespond with a single JSON object only."},
                          {"role": "user", "content": user}],
                response_format={"type": "json_object"},
                max_completion_tokens=max_tokens * 4,  # reasoning models spend tokens thinking
            )
            text = r.choices[0].message.content or "{}"
            self._last_ok, self._last_error = utcnow(), None
            return LLMResult(json.loads(text), r.model, None, (time.perf_counter() - t0) * 1000)
        except Exception as e:  # noqa: BLE001 — surface any provider failure as data
            self._last_error = f"{type(e).__name__}: {str(e)[:200]}"
            log.warning("LLM error: %s", self._last_error)
            return LLMResult(None, None, self._last_error, (time.perf_counter() - t0) * 1000)

    def status(self) -> ProviderStatus:
        if not self.configured:
            st, detail = ProviderState.unconfigured, "missing OPENAI_API_KEY"
        elif self._last_error:
            st, detail = ProviderState.degraded, self._last_error
        else:
            st, detail = ProviderState.ok, f"model {self.s.openai_model}"
        return ProviderStatus(id="openai", name="OpenAI reasoning", category="reasoning", state=st, detail=detail,
                              last_success=self._last_ok, last_error=self._last_error, requires=["OPENAI_API_KEY"],
                              docs_url="https://platform.openai.com/docs")


_llm: LLM | None = None


def get_llm() -> LLM:
    global _llm
    if _llm is None:
        _llm = LLM()
    return _llm
