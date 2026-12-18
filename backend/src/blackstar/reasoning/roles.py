"""Agent role logic. Each function is what one Blackstar agent does.

uAgent wrappers (agents/) and the in-process fallback both call these, so a
result is identical regardless of transport. Inputs/outputs are plain JSON.
"""

from __future__ import annotations

import asyncio
import json
import math
import statistics
from datetime import datetime, timedelta

from ..analysis.news import dedupe_and_cluster, focus_query
from ..config import get_settings
from ..geo.registry import ASSETS, INSTRUMENTS, haversine_km
from ..graph.exposure import map_event
from ..providers import registry as P
from ..providers.base import ProviderUnavailable
from ..schemas import (Event, EventCategory, Exposure, MarketCheck, NewsItem, RiskDecision,
                       SatelliteObservation, Thesis, utcnow)
from .llm import get_llm

# ---------------------------------------------------------------------------
# 0. Signal detection (Black Swan layer)
# ---------------------------------------------------------------------------


async def detect_events(states: list[str], commodities: list[str], assets: list[str]) -> dict:
    """Pull every physical feed, keep events relevant to the scope, rank by severity × relevance."""
    errors: dict[str, str] = {}

    async def grab(name, coro):
        try:
            return await coro
        except ProviderUnavailable as e:
            errors[name] = f"{e.state.value}: {e.detail}"
        except Exception as e:  # noqa: BLE001
            errors[name] = f"error: {type(e).__name__}: {e}"
        return []

    usgs, nws, firms, eia = await asyncio.gather(
        grab("usgs", P.usgs.events("2.5_week")), grab("nws", P.nws.events("Severe")),
        grab("firms", P.firms.events()), grab("eia", P.eia.inventory_events()))
    all_events: list[Event] = [*usgs, *nws, *firms, *eia]
    st, cm = set(states), set(commodities)
    asset_pts = [ASSETS[a].location for a in assets if a in ASSETS]
    scored = []
    for e in all_events:
        rel = 0.0
        if st and set(e.states) & st:
            rel += 0.5
        if cm and set(e.commodities) & cm:
            rel += 0.6
        if e.location and asset_pts:
            d = min(haversine_km(e.location, p) for p in asset_pts)
            rel += max(0.0, 1 - d / 300)
        if not st and not cm and not asset_pts:
            rel = 0.3
        if rel > 0:
            e = e.model_copy(update={"severity": e.severity})
            scored.append((e.severity * min(rel, 1.5), e))
    scored.sort(key=lambda x: x[0], reverse=True)
    return {"events": [e.model_dump(mode="json") for _, e in scored[:40]],
            "scanned": {"usgs": len(usgs), "nws": len(nws), "firms": len(firms), "eia": len(eia)},
            "errors": errors}


# ---------------------------------------------------------------------------
# 1. Orbital Sentinel
# ---------------------------------------------------------------------------


async def orbital_sentinel(asset_id: str) -> dict:
    try:
        from ..orbital.service import orbital_assessment
    except Exception as e:  # noqa: BLE001
        return {"asset_id": asset_id, "scenes": [], "observations": [], "ladder": [],
                "errors": {"orbital": f"orbital service not available: {e}"}}
    # NAIP is flown every ~2 years, so a full assessment is reusable for hours. Cache it on disk
    # (shared by the agent process and the API) so a run does not rebuild imagery every time.
    import time as _t
    from ..config import get_settings
    cache = get_settings().data_dir / "cache" / f"orbital_result_{asset_id}.json"
    if cache.exists() and _t.time() - cache.stat().st_mtime < 6 * 3600:
        out = json.loads(cache.read_text())
        out.setdefault("errors", {})
        out["cache_note"] = f"orbital assessment cached {int((_t.time() - cache.stat().st_mtime) / 60)} min ago"
        return out
    res = await orbital_assessment(asset_id)
    out = json.loads(json.dumps(res, default=_dump))
    if out.get("observations"):
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps(out))
        tmp.replace(cache)
    return out


def _dump(o):
    if hasattr(o, "model_dump"):
        return o.model_dump(mode="json")
    if isinstance(o, datetime):
        return o.isoformat()
    return str(o)


# ---------------------------------------------------------------------------
# 2. News Intelligence
# ---------------------------------------------------------------------------


async def news_intelligence(keywords: list[str], tickers: list[str], timespan: str = "3d",
                            summarize: bool = True) -> dict:
    errors: dict[str, str] = {}
    items: list[NewsItem] = []
    q = focus_query(keywords) if keywords else "crude oil OR natural gas"

    async def run(name, coro):
        try:
            items.extend(await coro)
        except ProviderUnavailable as e:
            errors[name] = f"{e.state.value}: {e.detail}"
        except Exception as e:  # noqa: BLE001
            errors[name] = f"error: {type(e).__name__}: {e}"

    tasks = [run("gdelt", P.gdelt.search(q, timespan=timespan)),
             run("serper", P.serper.search(" OR ".join(keywords[:4]) or q))]
    for t in tickers[:4]:
        tasks.append(run(f"sec:{t}", P.sec.recent_filings(t)))
    await asyncio.gather(*tasks)
    # collapse per-ticker SEC errors into one entry
    sec_errs = {k: v for k, v in errors.items() if k.startswith("sec:")}
    if sec_errs:
        for k in sec_errs:
            errors.pop(k)
        errors["sec"] = next(iter(sec_errs.values()))
    items = [i for i in items if i.language in (None, "English", "en", "english")]
    enriched, clusters = dedupe_and_cluster(items)
    enriched.sort(key=lambda i: (i.impact, i.published_at), reverse=True)
    summary = None
    if summarize and clusters:
        top = clusters[:8]
        lines = [f"[{c.id}] {c.lead_headline} — outlets: {', '.join(c.outlets[:4])}; {len(c.items)} items; "
                 f"velocity {c.velocity_per_hour}/h; tags {[t.value for t in c.tags]}" for c in top]
        r = await get_llm().json(
            "You are Blackstar's News Intelligence agent. Summarize ONLY what the headlines state. Attribute every "
            "claim to cluster ids in brackets. Do not invent facts, numbers or quotes. Flag stale/duplicative items.",
            f"Focus: {keywords}\nClusters:\n" + "\n".join(lines) +
            '\nReturn {"summary": str, "key_events": [{"cluster_id": str, "what": str, "why_it_matters": str}]}')
        summary = {"text": r.data.get("summary") if r.data else None, "key_events": (r.data or {}).get("key_events", []),
                   "model": r.model, "error": r.error, "mode": "llm" if r.data else "unavailable"}
    return {"query": q, "items": [i.model_dump(mode="json") for i in enriched[:80]],
            "clusters": [c.model_dump(mode="json") for c in clusters[:30]], "summary": summary, "errors": errors}


# ---------------------------------------------------------------------------
# 3. National Shock Mapper
# ---------------------------------------------------------------------------


def shock_mapper(events: list[dict]) -> dict:
    out_assets, out_exp = {}, {}
    per_event = []
    for ed in events:
        e = Event.model_validate(ed)
        assets, exps = map_event(e)
        per_event.append({"event_id": e.id, "assets": [{"id": a.id, "name": a.name, "distance_km": round(d, 1)}
                                                      for a, d in assets[:10]],
                          "exposures": [x.model_dump() for x in exps]})
        for a, d in assets:
            out_assets.setdefault(a.id, {"id": a.id, "name": a.name, "type": a.type.value, "distance_km": round(d, 1),
                                         "event_id": e.id})
        for x in exps:
            k = (x.target, x.order)
            if k not in out_exp or out_exp[k]["magnitude"] < x.magnitude:
                out_exp[k] = x.model_dump() | {"event_id": e.id}
    exps = sorted(out_exp.values(), key=lambda x: (x["order"], -x["magnitude"]))
    return {"assets": list(out_assets.values()), "exposures": exps, "per_event": per_event}


# ---------------------------------------------------------------------------
# 4. Cross-Asset Analysis
# ---------------------------------------------------------------------------


def _returns(closes: list[float]) -> list[float]:
    return [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]


def _corr(a: list[float], b: list[float]) -> float | None:
    n = min(len(a), len(b))
    if n < 15:
        return None
    a, b = a[-n:], b[-n:]
    try:
        return round(statistics.correlation(a, b), 3)
    except statistics.StatisticsError:
        return None


async def cross_asset(symbols: list[str], event_time: str | None, expected: dict[str, str]) -> dict:
    """For each instrument: quote, realized vol, move since event, z-score, priced-in estimate, correlations."""
    errors: dict[str, str] = {}
    t_event = datetime.fromisoformat(event_time) if event_time else None
    hist: dict[str, list] = {}
    quotes: dict[str, dict] = {}

    async def load(sym):
        try:
            quotes[sym] = (await P.market.quote(sym)).model_dump(mode="json")
        except (ProviderUnavailable, KeyError) as e:
            errors[f"quote:{sym}"] = getattr(e, "detail", str(e))
        try:
            hist[sym] = (await P.market.history(sym)).bars
        except (ProviderUnavailable, KeyError) as e:
            errors[f"history:{sym}"] = getattr(e, "detail", str(e))

    syms = list(dict.fromkeys([s for s in symbols if s in INSTRUMENTS] + ["SPY", "BTC"]))[:10]
    await asyncio.gather(*(load(s) for s in syms))
    rets = {s: _returns([b.c for b in bars]) for s, bars in hist.items()}
    checks = []
    for s in syms:
        mc = MarketCheck(instrument=s, quote=quotes.get(s))
        bars = hist.get(s, [])
        r = rets.get(s, [])
        if len(r) >= 10:
            vol_d = statistics.pstdev(r[-30:])
            mc.realized_vol_pct = round(vol_d * math.sqrt(252) * 100, 2)
            if t_event and bars:
                before = [b for b in bars if b.t <= t_event]
                ref = before[-1].c if before else bars[0].c
                last = quotes[s]["price"] if s in quotes else bars[-1].c
                move = math.log(last / ref)
                days = max(1.0, (utcnow() - t_event).total_seconds() / 86400)
                mc.move_since_event_pct = round(move * 100, 3)
                mc.zscore_move = round(move / (vol_d * math.sqrt(days)), 2) if vol_d > 0 else None
                exp_dir = expected.get(s)
                if exp_dir in ("up", "down") and mc.zscore_move is not None:
                    signed = mc.zscore_move if exp_dir == "up" else -mc.zscore_move
                    # ~1σ move in the expected direction since the event ≈ largely priced
                    mc.priced_in = round(max(0.0, min(1.0, signed / 1.5)), 3)
                    mc.notes.append(f"Expected {exp_dir}; moved {mc.move_since_event_pct:+.2f}% "
                                    f"({mc.zscore_move:+.2f}σ over {days:.1f}d).")
        else:
            mc.notes.append("insufficient price history for volatility/priced-in analysis")
        for o in syms:
            if o != s and o in rets and r:
                c = _corr(r[-60:], rets[o][-60:])
                if c is not None:
                    mc.related[o] = c
        checks.append(mc)
    # Context: is the crypto/energy relationship meaningful right now?
    notes = []
    btc_cl = next((c.related.get("CL") or c.related.get("USO") for c in checks if c.instrument == "BTC"), None)
    if btc_cl is not None:
        notes.append(f"60d daily-return correlation BTC vs crude proxy = {btc_cl:+.2f} "
                     f"({'not meaningful' if abs(btc_cl) < 0.3 else 'material'} under current regime).")
    return {"checks": [c.model_dump(mode="json") for c in checks], "context": notes, "errors": errors}


# ---------------------------------------------------------------------------
# 5. Thesis agents (bull / bear) and Contrarian
# ---------------------------------------------------------------------------

THESIS_SYS = ("You are a {stance} analyst on Blackstar's commodity desk. Argue the strongest honest {stance} case for "
              "{instrument} using ONLY the evidence provided (cite evidence ids in brackets). Never invent data. "
              "If evidence is weak say so and lower strength. strength is 0..1 = how compelling the case is on this "
              "evidence alone.")
CONTRA_SYS = ("You are Blackstar's Contrarian agent. Your job is to DISPROVE the leading thesis for {instrument}. "
              "Look for: stale news, duplicate coverage, weak or single sources, satellite artifacts (cloud, low "
              "resolution, shadow geometry, detection-only), already-priced-in moves, low liquidity, contradictory "
              "market behaviour, alternative explanations. Cite evidence ids. strength 0..1 = how badly the leading "
              "thesis is damaged.")


def _evidence_digest(ev: dict) -> str:
    lines = []
    for e in ev.get("events", [])[:8]:
        lines.append(f"[{e['id']}] EVENT {e['category']} sev={e['severity']:.2f} {e['title']} "
                     f"({e['source']['name']}, {e['occurred_at']})")
    for n in ev.get("news", [])[:10]:
        lines.append(f"[{n['id']}] NEWS {n['outlet']} q={n['source']['quality']:.2f} novelty={n['novelty']:.2f} "
                     f"{n['published_at'][:16]} — {n['headline']}")
    for o in ev.get("observations", [])[:4]:
        lines.append(f"[{o['id']}] SAT {o['method']} status={o['status']} conf={o['confidence']:.2f} "
                     f"fillΔ={o.get('est_fill_change')} caveats={o.get('caveats', [])[:2]}")
    for x in ev.get("exposures", [])[:8]:
        lines.append(f"EXPOSURE o{x['order']} {x['target']} {x['direction']} mag={x['magnitude']:.2f}: "
                     f"{' → '.join(x['path'])}")
    for m in ev.get("market", [])[:6]:
        q = m.get("quote") or {}
        lines.append(f"MARKET {m['instrument']} px={q.get('price')} 1d={q.get('change_pct_1d')} "
                     f"since_event={m.get('move_since_event_pct')}% z={m.get('zscore_move')} "
                     f"priced_in={m.get('priced_in')} vol={m.get('realized_vol_pct')}")
    for c in ev.get("context", []):
        lines.append(f"CONTEXT {c}")
    return "\n".join(lines) or "NO EVIDENCE"


def _heuristic_thesis(stance: str, instrument: str, ev: dict) -> Thesis:
    exps = [x for x in ev.get("exposures", []) if x["target"] == instrument]
    want = "up" if stance == "bullish" else "down"
    sup = [x for x in exps if x["direction"] == want]
    strength = round(min(1.0, sum(x["magnitude"] for x in sup)), 3)
    pts = [" → ".join(x["path"]) for x in sup[:3]] or ["No mapped exposure supports this direction."]
    return Thesis(stance=stance, instrument=instrument, direction="long" if stance == "bullish" else "short",
                  argument=f"Heuristic {stance} case from the exposure graph ({len(sup)} supporting paths).",
                  key_points=pts, invalidation=["Opposing exposures dominate", "Move already priced"],
                  strength=strength, produced_by=f"{stance}_analyst", reasoning_mode="heuristic")


async def thesis(stance: str, instrument: str, ev: dict) -> dict:
    llm = get_llm()
    if not llm.configured:
        return _heuristic_thesis(stance, instrument, ev).model_dump()
    r = await llm.json(THESIS_SYS.format(stance=stance, instrument=instrument),
                       _evidence_digest(ev) + '\nReturn {"argument": str, "key_points": [str], '
                                              '"invalidation": [str], "strength": number}')
    if not r.data:
        t = _heuristic_thesis(stance, instrument, ev)
        t.argument += f" (LLM unavailable: {r.error})"
        return t.model_dump()
    d = r.data
    return Thesis(stance=stance, instrument=instrument, direction="long" if stance == "bullish" else "short",
                  argument=str(d.get("argument", ""))[:2000], key_points=[str(x) for x in d.get("key_points", [])][:6],
                  invalidation=[str(x) for x in d.get("invalidation", [])][:5],
                  strength=max(0.0, min(1.0, float(d.get("strength", 0)))), produced_by=f"{stance}_analyst",
                  reasoning_mode="llm", model=r.model).model_dump()


def _heuristic_contrarian(instrument: str, ev: dict, leading: str) -> Thesis:
    pts, s = [], 0.0
    obs = ev.get("observations", [])
    if obs and all(o["status"] != "observed" for o in obs):
        pts.append("Satellite evidence is inconclusive/unavailable — no physical confirmation.")
        s += 0.2
    news = ev.get("news", [])
    if news and len({n["outlet"] for n in news[:10]}) <= 2:
        pts.append("News coverage concentrated in ≤2 outlets.")
        s += 0.15
    if news and sum(n["novelty"] < 0.5 for n in news[:10]) >= 5:
        pts.append("Most top headlines are near-duplicates (low novelty).")
        s += 0.15
    for m in ev.get("market", []):
        if m["instrument"] == instrument and (m.get("priced_in") or 0) > 0.6:
            pts.append(f"{instrument} already moved {m.get('move_since_event_pct')}% in the expected direction.")
            s += 0.3
    if not ev.get("events"):
        pts.append("No physical/official event detected in scope.")
        s += 0.3
    mk = next((m for m in ev.get("market", []) if m["instrument"] == instrument), None)
    if not mk or not mk.get("quote"):
        pts.append(f"No live market data for {instrument}: reaction and pricing cannot be verified.")
        s += 0.25
    exps = [x for x in ev.get("exposures", []) if x["target"] == instrument and x["order"] == 1]
    if exps and all("Proximity risk" in x.get("rationale", "") for x in exps):
        confirm = [n for n in news if "supply_disruption" in n.get("tags", []) and n["source"]["quality"] >= 0.6]
        if not confirm:
            pts.append("Exposure is proximity-based (hazard near infrastructure); no credible report of an actual "
                       "outage or disruption.")
            s += 0.3
    return Thesis(stance="contrarian", instrument=instrument, direction="flat",
                  argument=f"Heuristic challenge to the {leading} thesis.", key_points=pts or ["No obvious flaw found."],
                  strength=round(min(1.0, s), 3), produced_by="contrarian", reasoning_mode="heuristic")


async def contrarian(instrument: str, ev: dict, leading: dict) -> dict:
    llm = get_llm()
    base = _heuristic_contrarian(instrument, ev, leading.get("stance", "leading"))
    if not llm.configured:
        return base.model_dump()
    r = await llm.json(CONTRA_SYS.format(instrument=instrument),
                       f"LEADING THESIS ({leading.get('stance')}): {leading.get('argument')}\n"
                       f"KEY POINTS: {leading.get('key_points')}\n\nEVIDENCE:\n{_evidence_digest(ev)}\n"
                       f"DETERMINISTIC RED FLAGS: {base.key_points}\n"
                       'Return {"argument": str, "key_points": [str], "alternative_explanations": [str], "strength": number}')
    if not r.data:
        base.argument += f" (LLM unavailable: {r.error})"
        return base.model_dump()
    d = r.data
    llm_s = max(0.0, min(1.0, float(d.get("strength", 0))))
    return Thesis(stance="contrarian", instrument=instrument, direction="flat", argument=str(d.get("argument", ""))[:2000],
                  key_points=([str(x) for x in d.get("key_points", [])] + base.key_points)[:8],
                  invalidation=[str(x) for x in d.get("alternative_explanations", [])][:5],
                  strength=round(max(llm_s, base.strength), 3),  # deterministic red flags set a floor
                  produced_by="contrarian", reasoning_mode="llm", model=r.model).model_dump()


# ---------------------------------------------------------------------------
# 6. Risk Guardian — deterministic; can shrink or veto, never enlarge
# ---------------------------------------------------------------------------


def risk_guardian(instrument: str, direction: str, conf: float, breakdown: dict, market: dict | None,
                  theses: list[dict], observations: list[dict], venue_available: bool) -> dict:
    s = get_settings()
    reasons, checks = [], {}
    mult = 1.0
    action = "trade"
    checks["confidence"] = conf
    if direction == "flat":
        return RiskDecision(approved=False, action="alert" if conf >= 0.4 else "reject", max_position_usd=0,
                            max_leverage=0, max_loss_usd=0, size_multiplier=0,
                            reasons=["No directional thesis survived; nothing to trade."], checks=checks).model_dump()
    if conf < s.risk_min_confidence:
        reasons.append(f"Confidence {conf:.2f} below minimum {s.risk_min_confidence:.2f}.")
        action = "wait" if conf >= 0.4 else "reject"
        mult = 0.0
    bull = max((t["strength"] for t in theses if t["stance"] == "bullish"), default=0)
    bear = max((t["strength"] for t in theses if t["stance"] == "bearish"), default=0)
    contra = max((t["strength"] for t in theses if t["stance"] == "contrarian"), default=0)
    disagreement = 1 - abs(bull - bear)
    checks |= {"bull": bull, "bear": bear, "contrarian": contra, "disagreement": round(disagreement, 3)}
    if contra >= 0.6:
        reasons.append(f"Contrarian strength {contra:.2f} ≥ 0.6: thesis materially challenged.")
        mult *= 0.3
        if action == "trade":
            action = "wait"
    elif contra >= 0.4:
        reasons.append(f"Contrarian strength {contra:.2f}: size halved.")
        mult *= 0.5
    if disagreement > 0.75:
        reasons.append(f"Bull/bear near parity (disagreement {disagreement:.2f}).")
        mult *= 0.5
    sat = [o for o in observations if o.get("status") == "observed"]
    if observations and not sat:
        reasons.append("Satellite confirmation unavailable/inconclusive; no leverage.")
        checks["leverage_cap_reason"] = "no physical confirmation"
    vol = (market or {}).get("realized_vol_pct")
    checks["realized_vol_pct"] = vol
    if vol is None:
        reasons.append("No volatility estimate: cannot size risk → no trade.")
        mult = 0.0
        action = "wait" if action == "trade" else action
    priced = (market or {}).get("priced_in")
    checks["priced_in"] = priced
    if priced is not None and priced > 0.7:
        reasons.append(f"Move ~{priced:.0%} priced in.")
        mult *= 0.3
        if action == "trade":
            action = "wait"
    if not venue_available:
        reasons.append("No execution venue configured for this instrument → paper only.")
    max_lev = s.risk_max_leverage if sat else 1.0
    pos = s.risk_max_position_usd * mult * min(1.0, conf / max(s.risk_min_confidence, 1e-6))
    if vol:
        daily = vol / 100 / math.sqrt(252)
        stop_loss = 2 * daily  # 2σ daily stop
        pos = min(pos, s.risk_max_loss_usd / max(stop_loss * max_lev, 1e-6) * max_lev)
        checks["stop_distance_pct"] = round(stop_loss * 100, 3)
    pos = round(max(0.0, min(pos, s.risk_max_position_usd)), 2)
    if action == "trade" and pos < 10:
        action = "wait"
        reasons.append("Risk-adjusted size below $10 minimum.")
    approved = action == "trade"
    max_loss = round(min(s.risk_max_loss_usd, pos * (checks.get("stop_distance_pct", 5) / 100) * max_lev), 2)
    if approved:
        reasons.append(f"Approved: ${pos:.0f} notional, ≤{max_lev:g}x, max loss ${max_loss:.2f}.")
    return RiskDecision(approved=approved, action=action, max_position_usd=pos if approved else 0.0,
                        max_leverage=max_lev if approved else 0.0, max_loss_usd=max_loss if approved else 0.0,
                        size_multiplier=round(mult, 3), reasons=reasons, checks=checks).model_dump()


def expected_move_pct(exposure_mag: float, vol_pct: float | None, horizon_days: float = 5) -> float | None:
    if vol_pct is None:
        return None
    return round(exposure_mag * vol_pct / math.sqrt(252) * math.sqrt(horizon_days), 3)


def obs_to_event(o: SatelliteObservation) -> Event | None:
    if o.status != "observed" or o.est_fill_change is None:
        return None
    a = ASSETS.get(o.asset_id)
    return Event(id=f"sat:{o.id}", category=EventCategory.satellite_observation,
                 title=f"Satellite: {a.name if a else o.asset_id} fill change {o.est_fill_change:+.1%}",
                 occurred_at=o.observed_at, location=a.location if a else None, states=[a.state] if a else [],
                 regions=[a.region] if a else [], severity=min(1.0, abs(o.est_fill_change) * 5),
                 commodities=a.commodities if a else [], source=o.source,
                 raw={"est_volume_change_bbl": o.est_volume_change_bbl, "change": o.est_volume_change_bbl or
                      (o.est_fill_change or 0), "z": 0})


def recent_cutoff(days: int = 10) -> datetime:
    return utcnow() - timedelta(days=days)


_ = Exposure  # re-exported type for agents
