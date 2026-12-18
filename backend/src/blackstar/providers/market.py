"""Market data providers + a router that picks the best configured source per instrument."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone

from ..geo.registry import INSTRUMENTS
from ..schemas import AssetClass, Bar, PriceHistory, Quote, SourceRef
from .base import Provider, ProviderUnavailable


@dataclass
class CoinbaseProvider(Provider):
    id: str = "coinbase"
    name: str = "Coinbase Exchange public market data"
    category: str = "market"
    docs_url: str | None = "https://docs.cdp.coinbase.com/exchange/reference/exchangerestapi_getproductticker"
    quality: float = 0.92
    default_ttl: float = 10
    min_interval: float = 0.12

    def enabled(self) -> bool:
        return self.settings.coinbase_enabled

    async def quote(self, product: str, symbol: str) -> Quote:
        self.ensure_ready()
        base = f"https://api.exchange.coinbase.com/products/{product}"
        (t, ft, st), (s, _, _) = await asyncio.gather(
            self.cached(f"t:{product}", lambda: self.request("GET", base + "/ticker")),
            self.cached(f"s:{product}", lambda: self.request("GET", base + "/stats"), ttl=60))
        price, op = float(t["price"]), float(s["open"])
        ts = datetime.fromisoformat(t["time"].replace("Z", "+00:00"))
        return Quote(symbol=symbol, price=price, change_pct_1d=(price / op - 1) * 100 if op else None, open=op,
                     high=float(s["high"]), low=float(s["low"]), volume=float(s["volume"]),
                     bid=float(t["bid"]), ask=float(t["ask"]), as_of=ts,
                     source=SourceRef(provider=self.id, name=self.name, url=base + "/ticker", observed_at=ts,
                                      fetched_at=ft, mode="cached" if st else "live", quality=self.quality))

    async def history(self, product: str, symbol: str, granularity: int = 3600) -> PriceHistory:
        self.ensure_ready()
        url = f"https://api.exchange.coinbase.com/products/{product}/candles"
        rows, ft, st = await self.cached(f"c:{product}:{granularity}",
                                         lambda: self.request("GET", url, params={"granularity": granularity}), ttl=120)
        bars = sorted([Bar(t=datetime.fromtimestamp(r[0], tz=timezone.utc), l=r[1], h=r[2], o=r[3], c=r[4], v=r[5])
                       for r in rows], key=lambda b: b.t)
        return PriceHistory(symbol=symbol, interval=f"{granularity}s", bars=bars,
                            source=SourceRef(provider=self.id, name=self.name, url=url, fetched_at=ft,
                                             mode="cached" if st else "live", quality=self.quality))


@dataclass
class FinnhubProvider(Provider):
    id: str = "finnhub"
    name: str = "Finnhub stock & ETF quotes"
    category: str = "market"
    requires: list[str] = None  # type: ignore[assignment]
    docs_url: str | None = "https://finnhub.io/docs/api/quote"
    quality: float = 0.85
    default_ttl: float = 20
    min_interval: float = 1.05  # free tier: 60 calls/min

    def __post_init__(self):
        self.requires = ["FINNHUB_API_KEY"]
        super().__post_init__()

    async def quote(self, ticker: str, symbol: str) -> Quote:
        self.ensure_ready()
        url = "https://finnhub.io/api/v1/quote"
        d, ft, st = await self.cached(ticker, lambda: self.request(
            "GET", url, params={"symbol": ticker}, headers={"X-Finnhub-Token": self.settings.finnhub_api_key}))
        if not d.get("c"):
            raise ProviderUnavailable(self.id, "degraded", f"no quote for {ticker}")  # type: ignore[arg-type]
        ts = datetime.fromtimestamp(d["t"], tz=timezone.utc)
        return Quote(symbol=symbol, price=d["c"], change_pct_1d=d.get("dp"), open=d.get("o"), high=d.get("h"),
                     low=d.get("l"), as_of=ts,
                     source=SourceRef(provider=self.id, name=self.name, url=f"https://finnhub.io/quote/{ticker}",
                                      observed_at=ts, fetched_at=ft, mode="cached" if st else "live",
                                      quality=self.quality))


@dataclass
class YahooProvider(Provider):
    """Opt-in. Unofficial public chart endpoint; disabled unless YAHOO_UNOFFICIAL_ENABLED=true."""

    id: str = "yahoo"
    name: str = "Yahoo Finance chart (unofficial, opt-in)"
    category: str = "market"
    docs_url: str | None = None
    quality: float = 0.7
    default_ttl: float = 60
    min_interval: float = 0.5

    def enabled(self) -> bool:
        return self.settings.yahoo_unofficial_enabled

    async def _chart(self, ticker: str, rng: str, interval: str):
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
        return await self.cached(f"{ticker}:{rng}:{interval}", lambda: self.request(
            "GET", url, params={"range": rng, "interval": interval}, headers={"User-Agent": "Mozilla/5.0"}))

    async def quote(self, ticker: str, symbol: str) -> Quote:
        self.ensure_ready()
        d, ft, st = await self._chart(ticker, "5d", "1d")
        m = d["chart"]["result"][0]["meta"]
        ts = datetime.fromtimestamp(m["regularMarketTime"], tz=timezone.utc)
        prev = m.get("chartPreviousClose") or m.get("previousClose")
        px = m["regularMarketPrice"]
        return Quote(symbol=symbol, price=px, change_pct_1d=(px / prev - 1) * 100 if prev else None,
                     high=m.get("regularMarketDayHigh"), low=m.get("regularMarketDayLow"),
                     volume=m.get("regularMarketVolume"), as_of=ts,
                     source=SourceRef(provider=self.id, name=self.name, url=f"https://finance.yahoo.com/quote/{ticker}",
                                      observed_at=ts, fetched_at=ft, mode="cached" if st else "delayed",
                                      quality=self.quality, license_note="Unofficial endpoint; research use"))

    async def history(self, ticker: str, symbol: str, rng: str = "3mo", interval: str = "1d") -> PriceHistory:
        self.ensure_ready()
        d, ft, st = await self._chart(ticker, rng, interval)
        r = d["chart"]["result"][0]
        q = r["indicators"]["quote"][0]
        bars = [Bar(t=datetime.fromtimestamp(t, tz=timezone.utc), o=o, h=h, l=lo, c=c, v=v)
                for t, o, h, lo, c, v in zip(r.get("timestamp", []), q["open"], q["high"], q["low"], q["close"],
                                             q["volume"]) if c is not None and o is not None]
        return PriceHistory(symbol=symbol, interval=interval, bars=bars,
                            source=SourceRef(provider=self.id, name=self.name, fetched_at=ft,
                                             mode="cached" if st else "delayed", quality=self.quality))


class MarketRouter:
    """Chooses provider per instrument; never fabricates — raises if nothing is configured."""

    EIA_SPOT = {"CL": "wti_spot", "BZ": "brent_spot", "NG": "henry_hub_spot"}

    def __init__(self, coinbase: CoinbaseProvider, finnhub: FinnhubProvider, yahoo: YahooProvider, eia):
        self.coinbase, self.finnhub, self.yahoo, self.eia = coinbase, finnhub, yahoo, eia

    async def quote(self, symbol: str) -> Quote:
        inst = INSTRUMENTS.get(symbol)
        if not inst:
            raise KeyError(symbol)
        ps = inst.provider_symbols
        errors: list[str] = []
        attempts = []
        if inst.asset_class == AssetClass.crypto and "coinbase" in ps:
            attempts.append(lambda: self.coinbase.quote(ps["coinbase"], symbol))
        if "finnhub" in ps:
            attempts.append(lambda: self.finnhub.quote(ps["finnhub"], symbol))
        if "yahoo" in ps:
            attempts.append(lambda: self.yahoo.quote(ps["yahoo"], symbol))
        if symbol in self.EIA_SPOT:
            attempts.append(lambda: self._eia_spot(symbol))
        for fn in attempts:
            try:
                return await fn()
            except ProviderUnavailable as e:
                errors.append(f"{e.provider}: {e.detail}")
        raise ProviderUnavailable("market", "unconfigured", "; ".join(errors) or "no provider for symbol")  # type: ignore[arg-type]

    async def _eia_spot(self, symbol: str) -> Quote:
        pts, src = await self.eia.series(self.EIA_SPOT[symbol], length=5)
        (d0, v0), (_, v1) = pts[0], pts[1]
        ts = datetime.fromisoformat(d0).replace(tzinfo=timezone.utc)
        src = src.model_copy(update={"mode": "delayed"})
        return Quote(symbol=symbol, price=v0, change_pct_1d=(v0 / v1 - 1) * 100, as_of=ts, source=src)

    async def history(self, symbol: str) -> PriceHistory:
        inst = INSTRUMENTS[symbol]
        ps = inst.provider_symbols
        errors = []
        if inst.asset_class == AssetClass.crypto and "coinbase" in ps:
            try:
                return await self.coinbase.history(ps["coinbase"], symbol, 86400)
            except ProviderUnavailable as e:
                errors.append(e.detail)
        if "yahoo" in ps:
            try:
                return await self.yahoo.history(ps["yahoo"], symbol)
            except ProviderUnavailable as e:
                errors.append(e.detail)
        if symbol in self.EIA_SPOT:
            try:
                pts, src = await self.eia.series(self.EIA_SPOT[symbol], length=90)
                bars = [Bar(t=datetime.fromisoformat(d).replace(tzinfo=timezone.utc), o=v, h=v, l=v, c=v)
                        for d, v in reversed(pts)]
                return PriceHistory(symbol=symbol, interval="1d", bars=bars, source=src)
            except ProviderUnavailable as e:
                errors.append(e.detail)
        raise ProviderUnavailable("market", "unconfigured", "; ".join(errors) or "no history provider")  # type: ignore[arg-type]
