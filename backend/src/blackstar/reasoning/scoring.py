"""Deterministic, inspectable scoring. Confidence is computed from evidence, not asserted by an LLM."""

from __future__ import annotations

import math
from datetime import datetime

from ..schemas import Event, MarketCheck, NewsItem, SatelliteObservation, Thesis, utcnow


def freshness(ts: datetime, half_life_h: float = 48) -> float:
    age_h = max(0.0, (utcnow() - ts).total_seconds() / 3600)
    return 0.5 ** (age_h / half_life_h)


def corroborators(primary: Event | None, events: list[Event], news: list[NewsItem]) -> list[str]:
    """Independent sources that confirm the *primary* event specifically (not merely the same topic)."""
    if primary is None:
        return []
    out: set[str] = set()
    for e in events:
        if e.id == primary.id or e.source.provider == primary.source.provider:
            continue
        if (set(e.commodities) & set(primary.commodities)) or (e.category == primary.category and set(e.states) & set(primary.states)):
            out.add(f"{e.source.provider}:{e.id}")
    for n in news:
        if n.source.quality < 0.6:
            continue
        same_place = bool(set(n.states) & set(primary.states)) or any(x in primary.title for x in n.entities)
        same_topic = bool(set(n.commodities) & set(primary.commodities)) or primary.category in n.tags
        if same_place and same_topic:
            out.add(f"news:{n.outlet}")
    return sorted(out)


def confidence(events: list[Event], news: list[NewsItem], obs: list[SatelliteObservation],
               theses: list[Thesis], market: MarketCheck | None, primary: Event | None = None,
               impact: float = 0.0) -> tuple[float, dict[str, float]]:
    conf_sources = corroborators(primary, events, news)
    # 1. Source quality: mean quality of the strongest pieces of evidence
    quals = sorted([e.source.quality for e in events] + [n.source.quality for n in news if n.impact >= 0.3],
                   reverse=True)[:8]
    src_q = sum(quals) / len(quals) if quals else 0.0
    # 2. Corroboration: independent confirmations of the primary event (diminishing returns)
    corr = 0.15 + 0.85 * (1 - math.exp(-len(conf_sources) / 2))
    # 3. Freshness of the primary signal
    fresh = max([freshness(e.occurred_at) for e in events] + [0.0])
    # 4. Satellite: observed observations contribute their own confidence; absent = neutral
    sat = [o for o in obs if o.status == "observed"]
    sat_c = max((o.confidence for o in sat), default=None)
    # 5. Agreement: bull vs bear strength gap, discounted by contrarian strength
    bull = max((t.strength for t in theses if t.stance == "bullish"), default=0.0)
    bear = max((t.strength for t in theses if t.stance == "bearish"), default=0.0)
    contra = max((t.strength for t in theses if t.stance == "contrarian"), default=0.0)
    agreement = max(0.0, abs(bull - bear)) * (1 - 0.6 * contra)
    # 6. Not already priced
    unpriced = 1 - (market.priced_in if market and market.priced_in is not None else 0.5)

    parts = {"source_quality": round(src_q, 3), "corroboration": round(corr, 3), "freshness": round(fresh, 3),
             "agreement": round(agreement, 3), "not_priced_in": round(unpriced, 3),
             "impact_strength": round(max(0.0, min(1.0, impact)), 3)}
    weights = {"source_quality": 0.15, "corroboration": 0.2, "freshness": 0.1, "agreement": 0.25,
               "not_priced_in": 0.1, "impact_strength": 0.2}
    if sat_c is not None:
        parts["satellite"] = round(sat_c, 3)
        weights = {k: v * 0.8 for k, v in weights.items()} | {"satellite": 0.2}
    # weighted geometric mean: any near-zero component drags confidence down
    logc = sum(w * math.log(max(parts[k], 0.02)) for k, w in weights.items()) / sum(weights.values())
    return round(math.exp(logc), 3), parts
