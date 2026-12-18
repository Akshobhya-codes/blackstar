"""Resolve a tracked item into the concrete scope the pipeline investigates."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..geo.registry import ASSETS, COMMODITIES, INSTRUMENTS, REGIONS
from ..schemas import AssetType, TrackedItem

COMMODITY_KEYWORDS = {
    "crude_wti": ["crude oil", "WTI", "oil prices", "refinery"],
    "gasoline": ["gasoline prices", "RBOB", "refinery"],
    "diesel": ["diesel", "distillate"],
    "natgas": ["natural gas", "Henry Hub", "LNG"],
    "lng": ["LNG export", "LNG terminal"],
    "power": ["power grid", "electricity prices", "ERCOT", "PJM"],
    "copper": ["copper"], "corn": ["corn crop"], "wheat": ["wheat crop"], "soybeans": ["soybeans"],
    "gold": ["gold price"], "containers": ["port congestion", "container shipping"],
}
CRYPTO_KEYWORDS = {"BTC": ["bitcoin"], "ETH": ["ethereum"], "SOL": ["solana"]}


@dataclass
class Scope:
    label: str
    assets: list[str] = field(default_factory=list)
    instruments: list[str] = field(default_factory=list)
    commodities: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    tickers: list[str] = field(default_factory=list)  # equities for SEC filings

    @property
    def storage_assets(self) -> list[str]:
        return [a for a in self.assets if ASSETS[a].type == AssetType.oil_storage]


def resolve(item: TrackedItem) -> Scope:
    s = Scope(label=item.label)
    if item.kind == "asset" and item.ref in ASSETS:
        a = ASSETS[item.ref]
        s.assets = [a.id]
        s.commodities = list(a.commodities)
        s.states = [a.state]
        s.tickers = list(a.tickers)
        s.keywords = [a.name.split(" (")[0].split(" /")[0]] + sum((COMMODITY_KEYWORDS.get(c, [])[:2] for c in a.commodities), [])
    elif item.kind == "instrument" and item.ref in INSTRUMENTS:
        i = INSTRUMENTS[item.ref]
        s.instruments = [i.symbol]
        s.commodities = list(i.commodities)
        if i.asset_class.value == "equity":
            s.tickers = [i.symbol]
            s.keywords = [i.name]
        elif i.symbol in CRYPTO_KEYWORDS:
            s.keywords = CRYPTO_KEYWORDS[i.symbol] + ["crypto market"]
        else:
            s.keywords = sum((COMMODITY_KEYWORDS.get(c, [])[:3] for c in i.commodities), []) or [i.name]
        s.assets = [a.id for a in ASSETS.values() if set(a.commodities) & set(s.commodities)][:12]
    elif item.kind == "region" and item.ref in REGIONS:
        r = REGIONS[item.ref]
        s.states = list(r.states)
        s.assets = [a.id for a in ASSETS.values() if a.region == r.id]
        s.commodities = sorted({c for a in s.assets for c in ASSETS[a].commodities})
        s.keywords = [r.name.split(" (")[0]] + ["energy", "refinery"]
    elif item.kind == "commodity" and item.ref in COMMODITIES:
        s.commodities = [item.ref]
        s.assets = [a.id for a in ASSETS.values() if item.ref in a.commodities]
        s.keywords = COMMODITY_KEYWORDS.get(item.ref, [COMMODITIES[item.ref]["name"]])
    else:  # free-text theme
        s.keywords = [item.ref]
    if not s.instruments:
        s.instruments = list(dict.fromkeys(sum((COMMODITIES[c]["instruments"][:3] for c in s.commodities
                                                 if c in COMMODITIES), [])))
    s.instruments = [x for x in s.instruments if x in INSTRUMENTS]
    if not s.states:
        s.states = sorted({ASSETS[a].state for a in s.assets})
    s.tickers = list(dict.fromkeys(s.tickers + sorted({t for a in s.assets for t in ASSETS[a].tickers})))[:6]
    return s
