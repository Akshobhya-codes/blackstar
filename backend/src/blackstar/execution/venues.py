"""Execution venues: paper (internal), 1024EX testnet, Riverbit testnet.

Safety rails (enforced here, independent of the Risk Guardian):
* production mode requires EXECUTION_MODE=production AND ALLOW_PRODUCTION=true; base URLs are testnet by default
* every order is clamped to RISK_MAX_POSITION_USD and RISK_MAX_LEVERAGE
* orders are created as `pending_review`; nothing is sent until a human approves it via the API
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass

from ..config import get_settings
from ..geo.registry import INSTRUMENTS
from ..providers.base import Provider, ProviderUnavailable
from ..schemas import ExecutionRecord, ProviderState, ProviderStatus, Quote, SourceRef, utcnow

# Blackstar instrument -> venue symbol. Proxies are labelled so the UI shows the basis risk.
VENUE_MAP = {
    "onex": {"CL": "OIL-USDC", "USO": "OIL-USDC", "BZ": "OIL-USDC", "GC": "GOLD-USDC", "GLD": "GOLD-USDC",
             "BTC": "BTC-USDC", "ETH": "ETH-USDC", "SOL": "SOL-USDC"},
    "riverbit": {"BTC": "BTC", "ETH": "ETH", "SOL": "SOL"},
}


@dataclass
class OneExVenue(Provider):
    id: str = "onex"
    name: str = "1024EX testnet (perps & prediction markets)"
    category: str = "execution"
    requires: list[str] = None  # type: ignore[assignment]
    docs_url: str | None = "https://www.1024ex.com/llms-full.txt"
    quality: float = 0.85
    default_ttl: float = 5

    def __post_init__(self):
        self.requires = ["ONEX_API_KEY", "ONEX_API_SECRET"]
        super().__post_init__()

    def base(self) -> str:
        return self.settings.onex_base_url.rstrip("/")

    def market_data_ok(self) -> bool:
        return True  # public endpoints are keyless

    async def ticker(self, market: str) -> Quote:
        d, ft, st = await self.cached(f"t:{market}", lambda: self.request(
            "GET", f"{self.base()}/api/v1/perp/markets/{market}/ticker"))
        t = d["data"]
        return Quote(symbol=market, price=float(t["lastPrice"]), bid=float(t["bid"]), ask=float(t["ask"]),
                     change_pct_1d=float(t.get("priceChangePercent24h") or 0), as_of=utcnow(),
                     source=SourceRef(provider=self.id, name=self.name, url=f"{self.base()}/api/v1/perp/markets/{market}/ticker",
                                      fetched_at=ft, mode="cached" if st else "live", quality=self.quality))

    async def prediction_markets(self) -> list[dict]:
        d, _, _ = await self.cached("pm", lambda: self.request("GET", f"{self.base()}/api/v1/prediction/markets"), ttl=120)
        return d.get("data", d) if isinstance(d, dict) else d

    def _sign(self, method: str, path: str, body: str) -> dict[str, str]:
        ts = str(int(time.time() * 1000))
        sig = hmac.new(self.settings.onex_api_secret.encode(), (ts + method.upper() + path + body).encode(),
                       hashlib.sha256).hexdigest()
        return {"X-API-KEY": self.settings.onex_api_key, "X-TIMESTAMP": ts, "X-SIGNATURE": sig,
                "Content-Type": "application/json"}

    async def submit(self, rec: ExecutionRecord) -> ExecutionRecord:
        self.ensure_ready()
        q = await self.ticker(rec.venue_symbol)  # type: ignore[arg-type]
        # marketable limit, 0.3% through the touch, size from notional
        px = q.ask * 1.003 if rec.side == "buy" else q.bid * 0.997
        size = rec.notional_usd / px
        path = "/api/v1/perp/orders"
        body_obj = {"market": rec.venue_symbol, "side": rec.side, "type": "limit", "price": f"{px:.2f}",
                    "size": f"{size:.3f}", "clientOrderId": f"bks-{rec.id[:20]}"}
        body = json.dumps(body_obj, separators=(",", ":"))
        rec.request = body_obj
        try:
            resp = await self.request("POST", self.base() + path, data=body, headers=self._sign("POST", path, body),
                                      retries=1)
            rec.response = resp if isinstance(resp, dict) else {"raw": resp}
            ok = isinstance(resp, dict) and resp.get("success", True)
            rec.status = "submitted" if ok else "rejected"
            rec.venue_order_id = str((resp.get("data") or {}).get("orderId", "")) if isinstance(resp, dict) else None
        except ProviderUnavailable as e:
            rec.status, rec.detail = "error", e.detail
        return rec


@dataclass
class RiverbitVenue(Provider):
    id: str = "riverbit"
    name: str = "Riverbit testnet (crypto perps)"
    category: str = "execution"
    requires: list[str] = None  # type: ignore[assignment]
    docs_url: str | None = "https://github.com/RiverBit-dex/riverbit-mm-sdk"
    quality: float = 0.8
    default_ttl: float = 5
    min_interval: float = 0.5  # ≤2 requests in flight per IP

    def __post_init__(self):
        self.requires = ["RIVERBIT_AGENT_PRIVATE_KEY", "RIVERBIT_MASTER_ADDRESS"]
        super().__post_init__()

    def sdk(self):
        try:
            import riverbit_mm  # official RiverBit SDK
            return riverbit_mm
        except ImportError:
            return None

    def status(self) -> ProviderStatus:
        st = super().status()
        if st.state == ProviderState.ok and self.sdk() is None:
            st.state, st.detail = ProviderState.degraded, "market data OK; order signing needs riverbit-mm-sdk installed"
        return st

    async def mids(self) -> dict[str, float]:
        d, _, _ = await self.cached("mids", lambda: self.request(
            "POST", f"{self.settings.riverbit_base_url}/info", json={"type": "allMids"}))
        return {k: float(v) for k, v in d.items()}

    async def submit(self, rec: ExecutionRecord) -> ExecutionRecord:
        """Marketable GTC limit via the official SDK (EIP-712 signed by the trade-only agent wallet)."""
        self.ensure_ready()
        if self.sdk() is None:
            rec.status, rec.detail = "error", "riverbit-mm-sdk not installed: cannot sign EIP-712 orders"
            return rec
        from riverbit_mm import ActionRejected, ExchangeClient, Order, RiverBitError, Signer, UnknownOutcome

        coin = rec.venue_symbol or ""
        notional = min(rec.notional_usd, 100.0)  # venue cap: 100 USDC per order on pre-testnet
        async with ExchangeClient(self.settings.riverbit_base_url,
                                  Signer(self.settings.riverbit_agent_private_key)) as ex:
            assets = await ex.info.assets()
            if coin not in assets:
                rec.status, rec.detail = "error", f"{coin} not listed on Riverbit"
                return rec
            asset = assets[coin]
            mid = (await self.mids()).get(coin)
            if not mid:
                rec.status, rec.detail = "error", f"no mid price for {coin}"
                return rec
            px = mid * (1.003 if rec.side == "buy" else 0.997)
            px_dec = max(0, 6 - asset.sz_decimals)  # perp price precision rule
            px = float(f"{px:.5g}")  # ≤5 significant figures
            price = f"{px:.{px_dec}f}".rstrip("0").rstrip(".") if px_dec else f"{px:.0f}"
            size = f"{notional / px:.{asset.sz_decimals}f}"
            if float(size) <= 0:
                rec.status, rec.detail = "error", "size rounds to zero at venue precision"
                return rec
            order = Order(asset=asset.index, is_buy=rec.side == "buy", price=price, size=size, tif="Gtc",
                          cloid=None)
            rec.request = order.to_obj() | {"coin": coin, "master": self.settings.riverbit_master_address}
            try:
                receipt = await ex.place(order)
                leg = receipt.legs[0] if receipt.legs else None
                rec.response = {"status": receipt.status, "oids": list(receipt.oids),
                                "leg": {"kind": str(leg.kind), "avg_px": leg.avg_px, "total_sz": leg.total_sz,
                                        "error": leg.error} if leg else None}
                rec.venue_order_id = str(receipt.oids[0]) if receipt.oids and receipt.oids[0] else None
                rec.status = "submitted" if receipt.all_ok else "rejected"
                rec.detail = leg.error if leg and leg.error else f"Riverbit {receipt.status}"
            except ActionRejected as e:
                rec.status, rec.detail = "rejected", f"action rejected: {e}"
            except UnknownOutcome as e:
                rec.status, rec.detail = "error", f"outcome unknown — check open orders: {e}"
            except RiverBitError as e:
                rec.status, rec.detail = "error", f"{type(e).__name__}: {e}"
        return rec


class PaperVenue:
    id = "paper"
    name = "Blackstar paper simulator"

    def status(self) -> ProviderStatus:
        return ProviderStatus(id="paper", name=self.name, category="execution", state=ProviderState.ok,
                              detail="simulated fills at live quote; no external orders")

    async def submit(self, rec: ExecutionRecord, quote: Quote | None) -> ExecutionRecord:
        if not quote:
            rec.status, rec.detail = "error", "no live quote to simulate fill"
            return rec
        px = (quote.ask or quote.price) if rec.side == "buy" else (quote.bid or quote.price)
        rec.status = "filled"
        rec.response = {"fill_price": px, "quote_source": quote.source.model_dump(mode="json"),
                        "qty": rec.notional_usd / px}
        rec.detail = f"Simulated fill at {px} ({quote.source.name}, {quote.source.mode.value})"
        return rec


onex = OneExVenue()
riverbit = RiverbitVenue()
paper = PaperVenue()
VENUES = {"onex": onex, "riverbit": riverbit, "paper": paper}


def venue_for(instrument: str) -> tuple[str, str | None]:
    """Pick the configured testnet venue for an instrument; falls back to paper."""
    s = get_settings()
    if s.execution_mode in ("testnet", "production"):
        for vid in ("onex", "riverbit"):
            sym = VENUE_MAP[vid].get(instrument)
            if sym and not VENUES[vid].missing_config():
                return vid, sym
    sym = VENUE_MAP["onex"].get(instrument) or VENUE_MAP["riverbit"].get(instrument)
    return "paper", sym


def build_order(run_id: str, instrument: str, direction: str, notional: float, leverage: float) -> ExecutionRecord:
    s = get_settings()
    if s.execution_mode == "production" and not s.allow_production:
        raise RuntimeError("production mode requested without ALLOW_PRODUCTION=true")
    vid, sym = venue_for(instrument)
    notional = min(notional, s.risk_max_position_usd)
    leverage = min(leverage, s.risk_max_leverage)
    mode = "paper" if vid == "paper" else ("production" if s.execution_mode == "production" else "testnet")
    inst = INSTRUMENTS.get(instrument)
    return ExecutionRecord(id=uuid.uuid4().hex, run_id=run_id, venue=vid, mode=mode, instrument=instrument,
                           venue_symbol=sym, side="buy" if direction == "long" else "sell", notional_usd=round(notional, 2),
                           leverage=leverage, status="pending_review",
                           detail=(f"Awaiting manual approval. {'Venue symbol ' + sym + ' is a proxy for ' + inst.name if sym and inst and sym.split('-')[0] not in instrument else ''}").strip())


async def approve_and_submit(rec: ExecutionRecord, quote: Quote | None) -> ExecutionRecord:
    if rec.status != "pending_review":
        raise ValueError(f"order is {rec.status}, not pending_review")
    if rec.venue == "paper":
        return await paper.submit(rec, quote)
    return await VENUES[rec.venue].submit(rec)
