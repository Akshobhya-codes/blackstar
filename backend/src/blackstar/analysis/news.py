"""Deterministic news feature extraction: dedupe, cluster, classify, entity-link, velocity.

These are transparent, auditable heuristics. The LLM layer (reasoning/) may add
interpretation on top but never replaces these source-attributed features.
"""

from __future__ import annotations

import re
from datetime import timedelta

from ..geo.registry import ASSETS, COMMODITIES, INSTRUMENTS
from ..schemas import EventCategory, NewsCluster, NewsItem, stable_id

_WORD = re.compile(r"[a-z0-9]+")
_STOP = set("the a an of to in on for and or with at by from as is are be after over into amid says said "
            "new its it this that will could may us u s".split())

CATEGORY_TERMS: dict[EventCategory, list[str]] = {
    EventCategory.supply_disruption: ["outage", "shutdown", "shut", "halt", "halted", "force majeure", "leak",
                                      "explosion", "fire at", "disruption", "offline", "restart", "closure", "closed"],
    EventCategory.inventory_report: ["inventories", "inventory", "stockpile", "stockpiles", "draw", "build",
                                     "storage", "crude stocks", "eia", "api data"],
    EventCategory.hurricane: ["hurricane", "tropical storm", "storm surge"],
    EventCategory.winter_storm: ["winter storm", "freeze", "blizzard", "arctic", "cold snap", "polar vortex"],
    EventCategory.heat: ["heat wave", "heatwave", "record heat"],
    EventCategory.wildfire: ["wildfire", "blaze", "fire weather"],
    EventCategory.flood: ["flood", "flooding"],
    EventCategory.earthquake: ["earthquake", "quake", "seismic"],
    EventCategory.policy: ["opec", "sanction", "tariff", "spr", "strategic petroleum reserve", "regulation",
                           "ferc", "epa", "doe", "white house", "congress", "executive order", "permit"],
    EventCategory.corporate: ["earnings", "guidance", "merger", "acquisition", "acquire", "deal", "ceo", "layoff",
                              "dividend", "buyback", "8-k", "10-q", "files"],
    EventCategory.macro: ["fed", "inflation", "cpi", "jobs report", "payrolls", "gdp", "rate cut", "rate hike",
                          "treasury", "yields", "recession", "dollar"],
    EventCategory.geopolitical: ["iran", "russia", "ukraine", "israel", "china", "venezuela", "houthi",
                                 "red sea", "strait of hormuz", "attack", "war"],
    EventCategory.market_move: ["surge", "plunge", "rally", "slump", "jump", "tumble", "soar", "sink", "record high"],
}

COMMODITY_TERMS = {
    "crude_wti": ["crude", "oil", "wti", "brent", "barrel", "cushing", "permian", "refinery", "opec"],
    "gasoline": ["gasoline", "rbob", "fuel prices", "pump prices"],
    "diesel": ["diesel", "distillate", "heating oil", "jet fuel"],
    "natgas": ["natural gas", "nat gas", "henry hub", "natgas", "gas prices", "gas storage"],
    "lng": ["lng", "liquefied natural gas", "sabine pass", "freeport lng", "export terminal"],
    "power": ["power grid", "electricity", "ercot", "pjm", "caiso", "blackout", "power prices", "data center"],
    "copper": ["copper"], "corn": ["corn"], "wheat": ["wheat"], "soybeans": ["soybean", "soybeans"],
    "gold": ["gold"], "containers": ["container", "shipping rates", "port congestion"],
}
CRYPTO_TERMS = {"BTC": ["bitcoin", "btc"], "ETH": ["ethereum", "ether", " eth "], "SOL": ["solana"]}

# Directional lexicon in *price* terms for the referenced commodity (supply-down ⇒ price-up).
UP_TERMS = ["outage", "shutdown", "halt", "draw", "drawdown", "cut", "disruption", "force majeure", "sanction",
            "attack", "surge", "rally", "jump", "soar", "tight", "deficit", "freeze", "hurricane", "explosion"]
DOWN_TERMS = ["build", "glut", "surplus", "restart", "resume", "reopen", "plunge", "slump", "tumble", "sink",
              "weak demand", "oversupply", "ceasefire", "increase output", "raise output"]

STATE_NAMES = {
    "texas": "TX", "louisiana": "LA", "oklahoma": "OK", "california": "CA", "new mexico": "NM",
    "north dakota": "ND", "alaska": "AK", "illinois": "IL", "indiana": "IN", "pennsylvania": "PA",
    "ohio": "OH", "new york": "NY", "new jersey": "NJ", "florida": "FL", "colorado": "CO", "wyoming": "WY",
    "utah": "UT", "arizona": "AZ", "iowa": "IA", "kansas": "KS", "virginia": "VA", "mississippi": "MS",
    "alabama": "AL", "gulf coast": "TX", "gulf of mexico": "LA", "houston": "TX", "cushing": "OK",
    "permian": "TX", "midland": "TX", "corpus christi": "TX", "port arthur": "TX", "lake charles": "LA",
}


def _tokens(s: str) -> set[str]:
    return {w for w in _WORD.findall(s.lower()) if w not in _STOP and len(w) > 2}


def enrich(item: NewsItem) -> NewsItem:
    h = " " + item.headline.lower() + " "
    tags = [c for c, terms in CATEGORY_TERMS.items() if any(t in h for t in terms)]
    comms = [c for c, terms in COMMODITY_TERMS.items() if any(t in h for t in terms)]
    tickers = set(item.tickers)
    for sym, terms in CRYPTO_TERMS.items():
        if any(t in h for t in terms):
            tickers.add(sym)
    for sym, inst in INSTRUMENTS.items():
        if inst.asset_class.value == "equity" and re.search(rf"\b{re.escape(inst.name.split()[0].lower())}\b", h) \
                and len(inst.name.split()[0]) > 4:
            tickers.add(sym)
    states = sorted({code for name, code in STATE_NAMES.items() if name in h})
    entities = [a.name for a in ASSETS.values() if a.name.split()[0].lower() in h and len(a.name.split()[0]) > 5]
    up = sum(t in h for t in UP_TERMS)
    dn = sum(t in h for t in DOWN_TERMS)
    sentiment = None if up == dn == 0 else (up - dn) / (up + dn)
    impact = min(1.0, 0.15 * len(tags) + 0.2 * len(comms) + 0.25 * item.source.quality
                 + (0.2 if EventCategory.supply_disruption in tags else 0))
    return item.model_copy(update={
        "tags": tags or [EventCategory.other], "commodities": comms, "tickers": sorted(tickers),
        "states": states, "entities": entities, "sentiment": sentiment, "impact": round(impact, 3)})


def dedupe_and_cluster(items: list[NewsItem], jaccard: float = 0.5) -> tuple[list[NewsItem], list[NewsCluster]]:
    """Exact-URL dedupe, then greedy headline-similarity clustering. Sets novelty & cluster ids."""
    seen_urls: set[str] = set()
    uniq: list[NewsItem] = []
    for it in sorted(items, key=lambda x: x.published_at):
        if it.url in seen_urls or not it.headline:
            continue
        seen_urls.add(it.url)
        uniq.append(it)
    clusters: list[dict] = []
    out: list[NewsItem] = []
    for it in uniq:
        tok = _tokens(it.headline)
        best = None
        for c in clusters:
            inter = len(tok & c["tok"])
            sim = inter / max(1, len(tok | c["tok"]))
            if sim >= jaccard and (best is None or sim > best[1]):
                best = (c, sim)
        if best:
            c = best[0]
            c["items"].append(it)
            c["tok"] |= tok
            novelty = round(1 - best[1], 3)
        else:
            c = {"id": stable_id(it.headline), "tok": tok, "items": [it]}
            clusters.append(c)
            novelty = 1.0
        out.append(it.model_copy(update={"cluster_id": c["id"], "novelty": novelty}))
    result: list[NewsCluster] = []
    for c in clusters:
        its = c["items"]
        first, last = its[0].published_at, its[-1].published_at
        hours = max((last - first) / timedelta(hours=1), 1.0)
        enriched = [enrich(i) for i in its]
        result.append(NewsCluster(
            id=c["id"], lead_headline=its[0].headline, items=[i.id for i in its],
            outlets=sorted({i.outlet for i in its}), first_seen=first, last_seen=last,
            velocity_per_hour=round(len(its) / hours, 3),
            tags=sorted({t for e in enriched for t in e.tags}, key=lambda x: x.value),
            commodities=sorted({x for e in enriched for x in e.commodities}),
            tickers=sorted({x for e in enriched for x in e.tickers})))
    return [enrich(i) for i in out], sorted(result, key=lambda c: (len(c.items), c.last_seen), reverse=True)


def focus_query(focus_terms: list[str]) -> str:
    terms = [f'"{t}"' if " " in t else t for t in focus_terms[:6]]
    return " OR ".join(terms)


COMMODITY_QUERY = {k: v[:4] for k, v in COMMODITY_TERMS.items()}
COMMODITY_QUERY["crude_wti"] = ["crude oil", "oil prices", "WTI", "refinery"]
COMMODITY_QUERY["natgas"] = ["natural gas", "Henry Hub", "LNG", "gas storage"]
