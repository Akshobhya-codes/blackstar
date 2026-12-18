"""Provider adapter base: HTTP with retries, rate-limit backoff, TTL caching,
status tracking and structured logging. Each external data source is one
subclass; nothing outside `providers/` talks to the network for data."""

from __future__ import annotations

import asyncio
import fcntl
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from ..config import Settings, get_settings
from ..schemas import ProviderState, ProviderStatus, utcnow

log = logging.getLogger("blackstar.providers")


class ProviderUnavailable(Exception):
    """Raised when a provider is unconfigured, disabled or failing."""

    def __init__(self, provider: str, state: ProviderState | str, detail: str):
        state = ProviderState(state)
        super().__init__(f"{provider}: {state.value}: {detail}")
        self.provider = provider
        self.state = state
        self.detail = detail


@dataclass
class _CacheEntry:
    value: Any
    stored: float
    fetched_at: datetime


@dataclass
class Provider:
    id: str
    name: str
    category: str
    requires: list[str] = field(default_factory=list)
    docs_url: str | None = None
    quality: float = 0.5  # source-tier prior used for SourceRef.quality
    default_ttl: float = 120.0
    min_interval: float = 0.0  # seconds between requests (politeness / rate limit)
    shared_rate_limit: bool = False  # enforce min_interval across ALL Blackstar processes (file lock)

    def __post_init__(self) -> None:
        self.settings: Settings = get_settings()
        self._cache: dict[str, _CacheEntry] = {}
        self._last_request = 0.0
        self._lock = asyncio.Lock()
        self._state = ProviderState.ok
        self._detail: str | None = None
        self._last_success: datetime | None = None
        self._last_error: str | None = None
        self._latency: float | None = None

    # -- configuration -----------------------------------------------------
    def missing_config(self) -> list[str]:
        return [k for k in self.requires if not getattr(self.settings, k.lower(), "")]

    def enabled(self) -> bool:
        return True

    def status(self) -> ProviderStatus:
        missing = self.missing_config()
        if not self.enabled():
            state, detail = ProviderState.disabled, "disabled in configuration"
        elif missing:
            state, detail = ProviderState.unconfigured, f"missing {', '.join(missing)}"
        else:
            state, detail = self._state, self._detail
        return ProviderStatus(
            id=self.id,
            name=self.name,
            category=self.category,
            state=state,
            detail=detail,
            last_success=self._last_success,
            last_error=self._last_error,
            latency_ms=self._latency,
            requires=self.requires,
            docs_url=self.docs_url,
        )

    def ensure_ready(self) -> None:
        st = self.status()
        if st.state in (ProviderState.unconfigured, ProviderState.disabled):
            raise ProviderUnavailable(self.id, st.state, st.detail or "")

    # -- caching -----------------------------------------------------------
    def cache_get(self, key: str, ttl: float | None = None) -> _CacheEntry | None:
        e = self._cache.get(key)
        if e and time.monotonic() - e.stored < (ttl if ttl is not None else self.default_ttl):
            return e
        return None

    def cache_stale(self, key: str) -> _CacheEntry | None:
        return self._cache.get(key)

    def cache_put(self, key: str, value: Any) -> None:
        self._cache[key] = _CacheEntry(value, time.monotonic(), utcnow())

    # -- HTTP ----------------------------------------------------------------
    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json: Any = None,
        data: Any = None,
        timeout: float = 20.0,
        retries: int = 3,
        expect: str = "json",
    ) -> Any:
        hdrs = {"User-Agent": self.settings.http_user_agent, "Accept": "*/*"}
        hdrs.update(headers or {})
        last_exc: Exception | None = None
        for attempt in range(retries):
            async with self._lock:
                if self.shared_rate_limit:
                    await asyncio.to_thread(self._shared_wait)
                else:
                    wait = self.min_interval - (time.monotonic() - self._last_request)
                    if wait > 0:
                        await asyncio.sleep(wait)
                    self._last_request = time.monotonic()
            t0 = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as c:
                    r = await c.request(method, url, params=params, headers=hdrs, json=json, data=data)
                self._latency = (time.perf_counter() - t0) * 1000
                if r.status_code == 429 or r.status_code >= 500:
                    retry_after = float(r.headers.get("Retry-After", 0) or 0)
                    delay = max(retry_after, 1.5 * (2**attempt))
                    self._mark_error(f"HTTP {r.status_code}", degraded=True)
                    log.warning("%s %s -> %s; retry in %.1fs", self.id, url, r.status_code, delay)
                    last_exc = httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
                    await asyncio.sleep(min(delay, 20))
                    continue
                if r.status_code >= 400:
                    body = r.text[:300]
                    self._mark_error(f"HTTP {r.status_code}: {body}")
                    raise ProviderUnavailable(self.id, ProviderState.down, f"HTTP {r.status_code}: {body}")
                self._mark_ok()
                if expect == "json":
                    return r.json()
                if expect == "bytes":
                    return r.content
                return r.text
            except (httpx.TransportError, httpx.TimeoutException) as e:
                self._latency = (time.perf_counter() - t0) * 1000
                last_exc = e
                self._mark_error(f"{type(e).__name__}: {e}")
                log.warning("%s transport error %s (attempt %d)", self.id, e, attempt + 1)
                await asyncio.sleep(1.0 * (2**attempt))
        raise ProviderUnavailable(self.id, ProviderState.down, str(last_exc))

    def _shared_wait(self) -> None:
        """Cross-process spacing: a lock file holds the wall-clock time of the last request."""
        path = self.settings.data_dir / "cache" / f"ratelimit_{self.id}"
        with open(path, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            try:
                last = float(f.read() or 0)
            except ValueError:
                last = 0.0
            wait = self.min_interval - (time.time() - last)
            if wait > 0:
                time.sleep(wait)
            f.seek(0)
            f.truncate()
            f.write(str(time.time()))
            fcntl.flock(f, fcntl.LOCK_UN)

    async def cached(self, key: str, fetch, ttl: float | None = None):
        """Return (value, fetched_at, from_stale_cache)."""
        hit = self.cache_get(key, ttl)
        if hit:
            return hit.value, hit.fetched_at, False
        try:
            value = await fetch()
            self.cache_put(key, value)
            return value, utcnow(), False
        except ProviderUnavailable:
            stale = self.cache_stale(key)
            if stale is not None:
                return stale.value, stale.fetched_at, True
            raise

    def _mark_ok(self) -> None:
        self._state = ProviderState.ok
        self._detail = None
        self._last_success = utcnow()

    def _mark_error(self, msg: str, degraded: bool = False) -> None:
        self._state = ProviderState.degraded if degraded else ProviderState.down
        self._detail = msg
        self._last_error = msg
