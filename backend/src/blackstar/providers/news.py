"""Public news & official-release providers.

Only headlines, timestamps, outlet, URL and permitted metadata are stored —
never article bodies. Paywalled outlets (e.g. Bloomberg) appear only as
headline metadata surfaced by GDELT / search APIs; we never fetch their pages.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from ..schemas import NewsItem, SourceRef, stable_id, utcnow
from .base import Provider

# Source-tier quality priors by outlet domain.
OUTLET_QUALITY = {
    "reuters.com": 0.92, "bloomberg.com": 0.92, "wsj.com": 0.9, "ft.com": 0.9, "apnews.com": 0.9,
    "cnbc.com": 0.82, "marketwatch.com": 0.78, "barrons.com": 0.82, "nytimes.com": 0.85,
    "spglobal.com": 0.88, "argusmedia.com": 0.88, "naturalgasintel.com": 0.82, "oilprice.com": 0.6,
    "rigzone.com": 0.72, "eia.gov": 0.98, "energy.gov": 0.95, "sec.gov": 0.98, "noaa.gov": 0.97,
    "usgs.gov": 0.97, "yahoo.com": 0.65, "finance.yahoo.com": 0.65, "seekingalpha.com": 0.55,
    "businesswire.com": 0.75, "prnewswire.com": 0.72, "globenewswire.com": 0.7, "houstonchronicle.com": 0.78,
    "fxstreet.com": 0.55, "investing.com": 0.6, "coindesk.com": 0.75, "theblock.co": 0.72,
}


def outlet_quality(domain: str) -> float:
    d = domain.lower().removeprefix("www.")
    if d in OUTLET_QUALITY:
        return OUTLET_QUALITY[d]
    for k, v in OUTLET_QUALITY.items():
        if d.endswith("." + k):
            return v
    if d.endswith(".gov"):
        return 0.95
    return 0.45


def _domain(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.")


# ---------------------------------------------------------------------------
@dataclass
class GDELTProvider(Provider):
    id: str = "gdelt"
    name: str = "GDELT 2.0 DOC API (global news metadata)"
    category: str = "news"
    docs_url: str | None = "https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/"
    quality: float = 0.6
    default_ttl: float = 900
    min_interval: float = 6.0  # GDELT asks for ≤1 request / 5 s
    shared_rate_limit: bool = True

    def enabled(self) -> bool:
        return self.settings.gdelt_enabled

    async def search(self, query: str, timespan: str = "3d", max_records: int = 75) -> list[NewsItem]:
        self.ensure_ready()
        q = (f"({query})" if " OR " in query else query) + " sourcelang:english sourcecountry:US"
        params = {"query": q, "mode": "artlist", "format": "json", "maxrecords": max_records,
                  "timespan": timespan, "sort": "datedesc"}

        async def fetch():
            text = await self.request("GET", "https://api.gdeltproject.org/api/v2/doc/doc", params=params,
                                      expect="text", timeout=40)
            if not text.strip().startswith("{"):
                # GDELT returns plain-text errors (rate limit / bad query) with HTTP 200
                from .base import ProviderUnavailable
                from ..schemas import ProviderState
                self._mark_error(text.strip()[:200], degraded=True)
                raise ProviderUnavailable(self.id, ProviderState.degraded, text.strip()[:200])
            import json
            return json.loads(text)

        data, fetched, stale = await self.cached(f"{q}:{timespan}", fetch)
        out: list[NewsItem] = []
        for a in data.get("articles", []) or []:
            try:
                ts = datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            except (KeyError, ValueError):
                continue
            dom = a.get("domain") or _domain(a["url"])
            out.append(NewsItem(
                id=f"gdelt:{stable_id(a['url'])}", headline=a.get("title", "").strip(), url=a["url"],
                outlet=dom, published_at=ts, language=a.get("language"), country=a.get("sourcecountry"),
                source=SourceRef(provider=self.id, name=f"{dom} via GDELT", url=a["url"], observed_at=ts,
                                 fetched_at=fetched, mode="cached" if stale else "live",
                                 quality=outlet_quality(dom), license_note="Headline metadata only"),
            ))
        return out


# ---------------------------------------------------------------------------
@dataclass
class SerperProvider(Provider):
    id: str = "serper"
    name: str = "Serper.dev Google News search"
    category: str = "news"
    requires: list[str] = None  # type: ignore[assignment]
    docs_url: str | None = "https://serper.dev"
    quality: float = 0.65
    default_ttl: float = 600

    def __post_init__(self):
        self.requires = ["SERPER_API_KEY"]
        super().__post_init__()

    async def search(self, query: str, period: str = "qdr:d", num: int = 40) -> list[NewsItem]:
        self.ensure_ready()
        body = {"q": query, "gl": "us", "hl": "en", "tbs": period, "num": num}
        data, fetched, stale = await self.cached(
            f"{query}:{period}",
            lambda: self.request("POST", "https://google.serper.dev/news", json=body,
                                 headers={"X-API-KEY": self.settings.serper_api_key, "Content-Type": "application/json"}))
        out: list[NewsItem] = []
        for a in data.get("news", []):
            ts = _parse_relative(a.get("date"), fetched)
            dom = _domain(a["link"])
            out.append(NewsItem(
                id=f"serper:{stable_id(a['link'])}", headline=a.get("title", "").strip(), url=a["link"],
                outlet=a.get("source") or dom, published_at=ts, language="en", country="US",
                source=SourceRef(provider=self.id, name=f"{a.get('source') or dom} via Serper", url=a["link"],
                                 observed_at=ts, fetched_at=fetched, mode="cached" if stale else "live",
                                 quality=outlet_quality(dom), license_note="Headline metadata only"),
            ))
        return out


def _parse_relative(s: str | None, now: datetime) -> datetime:
    """Serper gives '3 hours ago' / '2 days ago' / 'Dec 17, 2026'."""
    if not s:
        return now
    parts = s.split()
    try:
        n = int(parts[0])
        unit = parts[1]
        delta = {"min": timedelta(minutes=n), "minute": timedelta(minutes=n), "minutes": timedelta(minutes=n),
                 "mins": timedelta(minutes=n), "hour": timedelta(hours=n), "hours": timedelta(hours=n),
                 "day": timedelta(days=n), "days": timedelta(days=n), "week": timedelta(weeks=n),
                 "weeks": timedelta(weeks=n)}.get(unit)
        if delta:
            return now - delta
    except (ValueError, IndexError):
        pass
    for fmt in ("%b %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return now


# ---------------------------------------------------------------------------
@dataclass
class SECProvider(Provider):
    id: str = "sec"
    name: str = "SEC EDGAR filings (8-K, 10-Q, 10-K)"
    category: str = "news"
    requires: list[str] = None  # type: ignore[assignment]
    docs_url: str | None = "https://www.sec.gov/search-filings/edgar-application-programming-interfaces"
    quality: float = 0.98
    default_ttl: float = 900
    min_interval: float = 0.15  # SEC fair-access: ≤10 req/s

    def __post_init__(self):
        self.requires = ["SEC_USER_AGENT"]
        super().__post_init__()
        self._cik: dict[str, str] | None = None

    def enabled(self) -> bool:
        return self.settings.sec_edgar_enabled

    def _h(self):
        return {"User-Agent": self.settings.sec_user_agent, "Accept": "application/json"}

    async def _cik_map(self) -> dict[str, str]:
        if self._cik is None:
            data, _, _ = await self.cached("tickers", lambda: self.request(
                "GET", "https://www.sec.gov/files/company_tickers.json", headers=self._h()), ttl=86400)
            self._cik = {v["ticker"].upper(): str(v["cik_str"]).zfill(10) for v in data.values()}
        return self._cik

    async def recent_filings(self, ticker: str, days: int = 21,
                             forms: tuple[str, ...] = ("8-K", "10-Q", "10-K", "6-K")) -> list[NewsItem]:
        self.ensure_ready()
        cik = (await self._cik_map()).get(ticker.upper())
        if not cik:
            return []
        data, fetched, stale = await self.cached(cik, lambda: self.request(
            "GET", f"https://data.sec.gov/submissions/CIK{cik}.json", headers=self._h()))
        r = data.get("filings", {}).get("recent", {})
        out: list[NewsItem] = []
        cutoff = (utcnow() - timedelta(days=days)).date().isoformat()
        for i, form in enumerate(r.get("form", [])):
            if form not in forms or r["filingDate"][i] < cutoff:
                continue
            acc = r["accessionNumber"][i].replace("-", "")
            url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/{r['primaryDocument'][i]}"
            items = r.get("items", [""] * len(r["form"]))[i]
            desc = r.get("primaryDocDescription", [""] * len(r["form"]))[i]
            ts_raw = r.get("acceptanceDateTime", [None] * len(r["form"]))[i]
            ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00")) if ts_raw else \
                datetime.fromisoformat(r["filingDate"][i]).replace(tzinfo=timezone.utc)
            out.append(NewsItem(
                id=f"sec:{acc}", url=url, outlet="sec.gov", published_at=ts, language="en", country="US",
                headline=f"{data.get('name', ticker)} filed {form}" + (f" (items {items})" if items else "")
                         + (f" — {desc}" if desc and desc.upper() != form else ""),
                tickers=[ticker.upper()],
                source=SourceRef(provider=self.id, name="SEC EDGAR", url=url, observed_at=ts, fetched_at=fetched,
                                 mode="cached" if stale else "live", quality=self.quality,
                                 license_note="US government public filing"),
            ))
        return out
