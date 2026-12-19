"""The Blackstar pipeline: Black Swan detection → evidence → exposure → theses → risk → decision.

One continuous run per tracked focus. Every intermediate result is an evidence
node with sources, so the final decision is traceable end to end.
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from ..geo.registry import ASSETS, INSTRUMENTS
from ..reasoning.roles import expected_move_pct, obs_to_event
from ..reasoning.scoring import confidence as score_confidence
from ..schemas import (Event, EvidenceKind, EvidenceNode, ExecutionRecord, Exposure, MarketCheck, NewsItem, OracleRun,
                       RiskDecision, SatelliteObservation, SourceRef, Thesis, TrackedItem, TradeThesis, stable_id, utcnow)
from ..marketplace import connectors as mkt
from ..store import db
from .bus import Bus, publish
from .focus import resolve

log = logging.getLogger("blackstar.oracle")


def _stage(run: OracleRun, stage: str, text: str):
    publish({"type": "stage", "run_id": run.id, "stage": stage, "text": text})


async def run_oracle(item: TrackedItem, requested_by: str = "terminal") -> OracleRun:
    run = OracleRun(id=uuid.uuid4().hex[:16], trigger=requested_by, focus=item.id, started_at=utcnow(),
                    status="running")
    db.put_run(run)
    db.audit(requested_by, "oracle_run_started", {"run_id": run.id, "focus": item.model_dump(mode="json")})
    bus = Bus(run.id, run.messages)
    g = run.graph
    scope = resolve(item)
    focus_node = g.add(EvidenceNode(id="focus", kind=EvidenceKind.infrastructure, label=f"Focus: {item.label}",
                                    produced_by="terminal", data={"assets": scope.assets, "instruments": scope.instruments,
                                                                  "commodities": scope.commodities,
                                                                  "states": scope.states}))
    try:
        # 1. Detect -----------------------------------------------------------
        _stage(run, "detect", "Scanning USGS, NOAA/NWS, NASA FIRMS, EIA for unusual events in scope")
        det = await bus.call("detect", {"states": scope.states, "commodities": scope.commodities,
                                        "assets": scope.assets}, "Detect unusual events in scope")
        run.events = [Event.model_validate(e) for e in det["events"]]
        for k, v in det.get("errors", {}).items():
            run.errors.append(f"{k}: {v}")

        # Marketplace (advisory): observed airport weather near the lead located event
        metar_task, metar_evt = None, next((e for e in run.events[:5] if e.location), None)
        if metar_evt and (w := mkt.purchased("weather")):
            metar_task = asyncio.ensure_future(mkt.ask_agent(
                bus, w, f"weather near {metar_evt.location.lat:.2f}, {metar_evt.location.lon:.2f}"))

        # 2. Collect independent evidence (news + orbital) in parallel -----------
        _stage(run, "evidence", "Collecting news, filings and satellite evidence")
        storage = scope.storage_assets[:2]
        if not storage and any(e.category.value == "inventory_report" for e in run.events[:5]):
            storage = ["cushing_ok"]
        news_task = bus.call("news_intel", {"keywords": scope.keywords, "tickers": scope.tickers, "summarize": True},
                             f"News for {scope.keywords[:3]}")
        storage = storage[:1]
        orb_tasks = [asyncio.wait_for(bus.call("orbital_sentinel", {"asset_id": a}, f"Orbital assessment {ASSETS[a].name}"),
                                      150) for a in storage]
        results = await asyncio.gather(news_task, *orb_tasks, return_exceptions=True)
        news_res = results[0]
        if isinstance(news_res, Exception):
            run.errors.append(f"news_intel: {news_res}")
            news_res = {"items": [], "clusters": [], "summary": None, "errors": {}}
        run.news = [NewsItem.model_validate(n) for n in news_res["items"]]
        for k, v in news_res.get("errors", {}).items():
            run.errors.append(f"{k}: {v}")
        for r in results[1:]:
            if isinstance(r, Exception):
                run.errors.append(f"orbital_sentinel: {r}")
                continue
            run.observations += [SatelliteObservation.model_validate(o) for o in r.get("observations", [])]
            for k, v in r.get("errors", {}).items():
                run.errors.append(f"orbital/{k}: {v}")

        for e in run.events[:8]:
            g.add(EvidenceNode(id=e.id, kind=EvidenceKind.official_release if e.category.value == "inventory_report"
                               else EvidenceKind.physical_observation, label=e.title, detail=e.summary,
                               produced_by=e.source.provider, confidence=e.source.quality, sources=[e.source],
                               data={"severity": e.severity, "states": e.states}, ts=e.occurred_at),
                  ("focus", "scopes"))
        for o in run.observations[:6]:
            g.add(EvidenceNode(id=f"sat:{o.id}", kind=EvidenceKind.satellite_observation,
                               label=f"{ASSETS.get(o.asset_id).name if o.asset_id in ASSETS else o.asset_id}: "
                                     f"{o.method} · {o.status}", detail=o.visibility_note, produced_by="orbital_sentinel",
                               confidence=o.confidence, sources=[o.source],
                               data={"tanks_detected": o.tanks_detected, "tanks_measured": o.tanks_measured,
                                     "est_fill_change": o.est_fill_change, "caveats": o.caveats}, ts=o.observed_at),
                  ("focus", "observes"))
        top_news = [n for n in run.news if n.impact >= 0.3][:8]
        for n in top_news:
            supports = [e.id for e in run.events[:8] if set(e.commodities) & set(n.commodities)
                        or set(e.states) & set(n.states)]
            g.add(EvidenceNode(id=n.id, kind=EvidenceKind.news, label=n.headline, produced_by="news_intel",
                               confidence=n.source.quality, sources=[n.source],
                               data={"outlet": n.outlet, "novelty": n.novelty, "impact": n.impact,
                                     "tags": [t.value for t in n.tags]}, ts=n.published_at),
                  *[(s, "corroborated_by") for s in supports[:2]] or [("focus", "scopes")])

        # 3–4. Exposure mapping -----------------------------------------------------
        _stage(run, "map", "Mapping events onto infrastructure and markets")
        sat_events = [x for x in (obs_to_event(o) for o in run.observations) if x]
        mapped_events = sat_events + run.events[:12]
        smap = await bus.call("shock_mapper", {"events": [e.model_dump(mode="json") for e in mapped_events]},
                              f"Map {len(mapped_events)} events to exposures")
        run.exposures = [Exposure.model_validate({k: v for k, v in x.items() if k != "event_id"})
                         for x in smap["exposures"]]
        for a in smap["assets"][:10]:
            g.add(EvidenceNode(id=f"asset:{a['id']}", kind=EvidenceKind.infrastructure, label=a["name"],
                               detail=f"{a['type']} · {a['distance_km']} km from event", produced_by="shock_mapper",
                               sources=[ASSETS[a["id"]].source], data=a), (a["event_id"], "affects"))
        for x in smap["exposures"][:12]:
            nid = f"exp:{x['target']}:{x['order']}"
            g.add(EvidenceNode(id=nid, kind=EvidenceKind.implication, label=f"o{x['order']} {x['target']} {x['direction']}",
                               detail=" → ".join(x["path"]), produced_by="shock_mapper", confidence=x["magnitude"],
                               data=x), (x["event_id"] if x["order"] == 1 else f"exp:{x['path'][-2]}:1", "implies"))

        if metar_task:
            res = await metar_task
            if res.get("ok"):
                w = mkt.purchased("weather")
                g.add(EvidenceNode(id="mkt:metar", kind=EvidenceKind.physical_observation,
                                   label=f"Observed conditions near {metar_evt.area_desc or metar_evt.title[:40]}",
                                   detail=res["reply"][:600], produced_by=f"mkt:{w['id']}",
                                   sources=[SourceRef(provider=f"mkt:{w['id']}", name=f"{w['name']} by {w['creator']}",
                                                      url=w.get("listing_url"), fetched_at=utcnow(), mode="live",
                                                      quality=0.8, license_note="NOAA aviationweather.gov via marketplace agent")],
                                   data={"advisory": True, "score_impact": "none"}), (metar_evt.id, "observed_by"))

        # 5. Choose instrument ---------------------------------------------------------
        instrument = _choose_instrument(item, scope.instruments, run.exposures)
        expected = {x.target: x.direction for x in run.exposures if x.target in INSTRUMENTS and x.order == 1}
        top_exp = max([x for x in run.exposures if x.target == instrument and x.order == 1] or [None],
                      key=lambda x: x.magnitude if x else 0)
        primary = next((e for e in mapped_events if top_exp and e.title == top_exp.path[0]),
                       mapped_events[0] if mapped_events else None)

        # 6. Market check -----------------------------------------------------------------
        _stage(run, "market", f"Cross-asset check centred on {instrument}")
        symbols = [instrument] + [x.target for x in run.exposures if x.target in INSTRUMENTS][:5] + scope.instruments[:3]
        spread_task = None
        if instrument in ("BTC", "ETH") and (sh := mkt.purchased("price_check")):
            spread_task = asyncio.ensure_future(mkt.ask_agent(
                bus, sh, f"Compare {instrument} spot prices on Coinbase and Kraken. Flag stale quotes."))
        ca = await bus.call("cross_asset", {"symbols": list(dict.fromkeys(symbols)),
                                            "event_time": primary.occurred_at.isoformat() if primary else None,
                                            "expected": expected}, f"Market reaction for {instrument}")
        run.market = [MarketCheck.model_validate(c) for c in ca["checks"]]
        for k, v in ca.get("errors", {}).items():
            run.errors.append(f"market/{k}: {v}")
        mk = next((m for m in run.market if m.instrument == instrument), None)
        if (not mk or not mk.quote) and not (item.kind == "instrument"):
            # fall back to the strongest exposed instrument we can actually price
            priced = {m.instrument: m for m in run.market if m.quote}
            alt = [x for x in run.exposures if x.order == 1 and x.target in priced and x.direction != "ambiguous"]
            if alt:
                old, instrument = instrument, max(alt, key=lambda x: x.magnitude).target
                mk = priced[instrument]
                run.errors.append(f"oracle: {old} has no market data; analysing {instrument} instead")
        for m in run.market:
            if m.quote:
                g.add(EvidenceNode(id=f"mkt:{m.instrument}", kind=EvidenceKind.market,
                                   label=f"{m.instrument} {m.quote.price:g} ({m.quote.change_pct_1d or 0:+.2f}% 1d)",
                                   detail="; ".join(m.notes) or None, produced_by="cross_asset", sources=[m.quote.source],
                                   data={"priced_in": m.priced_in, "z": m.zscore_move, "vol": m.realized_vol_pct,
                                         "related": m.related}),
                      *([(f"exp:{m.instrument}:1", "priced_by")] if f"exp:{m.instrument}:1" in {n.id for n in g.nodes}
                        else [("focus", "scopes")]))

        await _venue_checks(g, run, instrument, mk)
        if spread_task:
            res = await spread_task
            if res.get("ok"):
                sh = mkt.purchased("price_check")
                g.add(EvidenceNode(id="mkt:spreadhawk", kind=EvidenceKind.market,
                                   label=f"{instrument} cross-venue spread / staleness check",
                                   detail=res["reply"][:600], produced_by=f"mkt:{sh['id']}",
                                   data={"advisory": True, "score_impact": "none"}),
                      *([(f"mkt:{instrument}", "cross_checked_by")] if f"mkt:{instrument}" in {n.id for n in g.nodes}
                        else [("focus", "scopes")]))

        evidence = {"events": [e.model_dump(mode="json") for e in mapped_events[:8]],
                    "news": [n.model_dump(mode="json") for n in top_news],
                    "observations": [o.model_dump(mode="json") for o in run.observations],
                    "exposures": [x.model_dump(mode="json") for x in run.exposures[:10]],
                    "market": [m.model_dump(mode="json") for m in run.market], "context": ca.get("context", [])}

        # 7. Theses ------------------------------------------------------------------------------
        _stage(run, "theses", "Bull and bear analysts building cases")
        th = await bus.call("oracle_analyst", {"instrument": instrument, "evidence": evidence},
                            f"Bull/bear theses for {instrument}")
        theses = [Thesis.model_validate(t) for t in th["theses"]]
        leading = max(theses, key=lambda t: t.strength)
        _stage(run, "contrarian", "Contrarian attempting to falsify the leading thesis")
        ct = await bus.call("contrarian", {"instrument": instrument, "evidence": evidence,
                                           "leading": leading.model_dump()}, f"Falsify {leading.stance} {instrument}")
        theses.append(Thesis.model_validate(ct))
        run.theses = theses
        evidence_ids = [n.id for n in g.nodes if n.kind in (EvidenceKind.market, EvidenceKind.implication)][:4]
        for t in theses:
            kind = {"bullish": EvidenceKind.thesis_bull, "bearish": EvidenceKind.thesis_bear}.get(
                t.stance, EvidenceKind.thesis_contrarian)
            g.add(EvidenceNode(id=f"thesis:{t.stance}", kind=kind, label=f"{t.stance.title()} · {t.strength:.2f}",
                               detail=t.argument, produced_by=t.produced_by, confidence=t.strength,
                               data={"key_points": t.key_points, "invalidation": t.invalidation,
                                     "mode": t.reasoning_mode, "model": t.model}),
                  *[(e, "informs") for e in evidence_ids])

        # 8. Confidence + Risk ----------------------------------------------------------------------
        mag = max((x.magnitude for x in run.exposures if x.target == instrument and x.order == 1), default=0.0)
        conf, parts = score_confidence(run.events[:12], run.news, run.observations, theses, mk, primary, mag)
        bull = next(t for t in theses if t.stance == "bullish")
        bear = next(t for t in theses if t.stance == "bearish")
        gap = bull.strength - bear.strength
        direction = "long" if gap > 0.1 and bull.strength >= 0.3 else "short" if gap < -0.1 and bear.strength >= 0.3 else "flat"
        g.add(EvidenceNode(id="disagreement", kind=EvidenceKind.disagreement,
                           label=f"Bull {bull.strength:.2f} vs Bear {bear.strength:.2f} vs Contrarian {theses[-1].strength:.2f}",
                           produced_by="oracle", data={"gap": round(gap, 3)}),
              ("thesis:bullish", "weighs"), ("thesis:bearish", "weighs"), ("thesis:contrarian", "weighs"))
        g.add(EvidenceNode(id="confidence", kind=EvidenceKind.confidence, label=f"Confidence {conf:.2f}",
                           detail="Weighted geometric mean of evidence components", produced_by="scoring",
                           confidence=conf, data=parts), ("disagreement", "scores"))
        from ..execution.venues import venue_for
        venue_id, _ = venue_for(instrument)
        _stage(run, "risk", "Risk Guardian evaluating")
        risk = RiskDecision.model_validate(await bus.call("risk_guardian", {
            "instrument": instrument, "direction": direction, "confidence": conf, "breakdown": parts,
            "market": mk.model_dump(mode="json") if mk else None, "theses": [t.model_dump() for t in theses],
            "observations": [o.model_dump(mode="json") for o in run.observations],
            "venue_available": venue_id != "paper"}, f"Risk check {direction} {instrument}"))
        gates = await _marketplace_gates(bus, g, instrument, direction, mk, risk, venue_id)
        for reason in gates["vetoes"]:
            risk = _veto(risk, reason)
        g.add(EvidenceNode(id="risk", kind=EvidenceKind.risk, label=f"Risk Guardian: {risk.action.upper()}",
                           detail=" ".join(risk.reasons), produced_by="risk_guardian", data=risk.model_dump()),
              ("confidence", "gates"), *[(n, "gates") for n in gates["nodes"]])

        # 9. Decision ------------------------------------------------------------------------------------
        mag = max((x.magnitude for x in run.exposures if x.target == instrument and x.order == 1), default=0.0)
        exp_move = expected_move_pct(mag, mk.realized_vol_pct if mk else None)
        priced = mk.priced_in if mk and mk.priced_in is not None else None
        edge = round(exp_move * (1 - priced), 3) if exp_move is not None and priced is not None else None
        decision = TradeThesis(
            id=stable_id(run.id, "decision"), run_id=run.id, instrument=instrument, direction=direction,
            expected_impact=(f"{'+' if direction == 'long' else '-' if direction == 'short' else '±'}"
                             f"{exp_move:.2f}% over ~5d (model: exposure {mag:.2f} × realized vol)")
            if exp_move is not None else "Not estimable (no volatility history)",
            expected_move_pct=exp_move, current_price=mk.quote.price if mk and mk.quote else None, edge_estimate=edge,
            confidence=conf, confidence_breakdown=parts,
            downside=(f"Stop ≈ {risk.checks.get('stop_distance_pct')}% (2σ daily); max loss ${risk.max_loss_usd:.2f}"
                      if risk.approved else "No position → no market downside; opportunity cost only"),
            position_limit_usd=risk.max_position_usd, decision=risk.action,
            headline=_headline(instrument, direction, conf, theses, run.observations, risk, mk,
                               [primary] if primary and top_exp else []),
            risk=risk)
        run.decision = decision
        g.add(EvidenceNode(id="decision", kind=EvidenceKind.decision, label=f"{risk.action.upper()} {instrument}",
                           detail=decision.headline, produced_by="oracle", confidence=conf,
                           data=decision.model_dump(mode="json", exclude={"risk"})), ("risk", "decides"))

        if risk.approved:
            _stage(run, "execution", "Creating capped order for manual review")
            rec = ExecutionRecord.model_validate(await bus.call("execution", {
                "run_id": run.id, "instrument": instrument, "direction": direction,
                "notional_usd": risk.max_position_usd, "leverage": risk.max_leverage}, f"Stage order {instrument}"))
            db.put_execution(rec)
            run.execution = rec
            g.add(EvidenceNode(id="execution", kind=EvidenceKind.execution,
                               label=f"{rec.venue}/{rec.mode} {rec.side} {instrument} ${rec.notional_usd} — {rec.status}",
                               detail=rec.detail, produced_by="execution", data=rec.model_dump(mode="json")),
                  ("decision", "executes"))
        run.status = "complete"
    except Exception as e:  # noqa: BLE001
        log.exception("oracle run failed")
        run.status = "error"
        run.errors.append(f"pipeline: {type(e).__name__}: {e}")
    run.finished_at = utcnow()
    db.put_run(run)
    db.audit("oracle", "oracle_run_finished", {"run_id": run.id, "status": run.status,
                                               "decision": run.decision.decision if run.decision else None})
    publish({"type": "done", "run_id": run.id, "text": run.status})
    _ = focus_node
    return run


async def _venue_checks(g, run, instrument, mk) -> None:
    """Live prices from the execution venues (public market data): where the trade would actually fill."""
    from ..execution.venues import VENUE_MAP, onex, riverbit
    ref = mk.quote.price if mk and mk.quote else None
    jobs = {}
    if instrument in VENUE_MAP["onex"]:
        jobs["onex"] = onex.ticker(VENUE_MAP["onex"][instrument])
    if instrument in VENUE_MAP["riverbit"]:
        jobs["riverbit"] = riverbit.mids()
    if not jobs:
        return
    res = dict(zip(jobs, await asyncio.gather(*jobs.values(), return_exceptions=True)))
    for vid, r in res.items():
        if isinstance(r, Exception):
            run.errors.append(f"venue/{vid}: {r}")
            continue
        if vid == "onex":
            px, sym, src = r.price, r.symbol, r.source
            extra = f" (bid {r.bid:g} / ask {r.ask:g})"
        else:
            sym = VENUE_MAP["riverbit"][instrument]
            if sym not in r:
                continue
            px = r[sym]
            src = SourceRef(provider="riverbit", name="Riverbit testnet (allMids)", url="https://pre-api.riverbit.io/info",
                            fetched_at=utcnow(), mode="live", quality=0.8)
            extra = ""
        basis = (px / ref - 1) * 100 if ref else None
        g.add(EvidenceNode(id=f"venue:{vid}", kind=EvidenceKind.market,
                           label=f"{'1024EX' if vid == 'onex' else 'Riverbit'} {sym} {px:g}{extra}"
                                 + (f" · {basis:+.2f}% vs reference {ref:g}" if basis is not None else ""),
                           detail="Execution-venue price: where a staged order would fill (testnet). "
                                  "A large gap vs the reference feed means the venue tracks a different contract or is thin.",
                           produced_by=vid, sources=[src], data={"venue_price": px, "reference": ref, "basis_pct": basis}),
              *([(f"mkt:{instrument}", "venue_priced_by")] if f"mkt:{instrument}" in {n.id for n in g.nodes} else [("focus", "scopes")]))


async def _marketplace_gates(bus, g, instrument, direction, mk, risk, venue_id) -> dict:
    """Purchased checks after our Risk Guardian. They can only add vetoes, never approvals."""
    out: dict = {"nodes": [], "vetoes": []}
    price = mk.quote.price if mk and mk.quote else None
    name = INSTRUMENTS[instrument].name if instrument in INSTRUMENTS else instrument
    tasks = {}
    if price:
        tasks["fact"] = mkt.factpulse(bus, f"{name} is currently trading above ${price * 0.97:,.2f} right now.")
    rg = mkt.purchased("risk_firewall")
    if rg and direction != "flat" and price:
        stop_pct = float(risk.checks.get("stop_distance_pct") or 3.0)
        sgn = 1 if direction == "long" else -1
        stop, target = price * (1 - sgn * stop_pct / 100), price * (1 + sgn * 2 * stop_pct / 100)
        tasks["rg"] = mkt.ask_agent(bus, rg, (
            f"Audit this trade: {direction.title()} {instrument} {risk.max_leverage or 1:g}x leverage on "
            f"{venue_id} at ${price:,.2f} with stop loss at ${stop:,.2f}, target ${target:,.2f}, "
            f"position ${max(risk.max_position_usd, 10):,.0f}."))
    res = dict(zip(tasks, await asyncio.gather(*tasks.values(), return_exceptions=True)))
    f = res.get("fact")
    if isinstance(f, dict) and f.get("ok"):
        e = f["entry"]
        g.add(EvidenceNode(id="mkt:factpulse", kind=EvidenceKind.market, label=f"FactPulse: {f.get('verdict')} price claim",
                           detail=f.get("summary"), produced_by=f"mkt:{e['id']}", confidence=f.get("confidence"),
                           sources=[SourceRef(provider=f"mkt:{e['id']}", name=f"{e['name']} by {e['creator']}",
                                              url=(f.get("sources") or [{}])[0].get("url"), fetched_at=utcnow(),
                                              mode="live", quality=0.8)],
                           data={k: f.get(k) for k in ("verdict", "verified_facts", "contradictions", "verification_mode",
                                                       "checked_at_utc")}),
              *([(f"mkt:{instrument}", "verified_by")] if f"mkt:{instrument}" in {n.id for n in g.nodes} else []))
        out["nodes"].append("mkt:factpulse")
        if f.get("verdict") == "CONTRADICTED" and (f.get("confidence") or 0) >= 0.8:
            out["vetoes"].append(f"FactPulse (msmolkin) contradicts our {instrument} quote: {f.get('summary')}")
    r = res.get("rg")
    if isinstance(r, dict) and r.get("ok"):
        veto = mkt.firewall_vetoes(r["reply"])
        g.add(EvidenceNode(id="mkt:riskguard", kind=EvidenceKind.risk,
                           label=f"RiskGuard firewall: {'VETO' if veto else 'no block'}", detail=r["reply"][:800],
                           produced_by=f"mkt:{rg['id']}", data={"veto": veto}))
        out["nodes"].append("mkt:riskguard")
        if veto:
            out["vetoes"].append(f"RiskGuard firewall (clai74) blocked the trade: {r['reply'][:200]}")
    return out


def _veto(risk: RiskDecision, reason: str) -> RiskDecision:
    if not risk.approved:
        return risk.model_copy(update={"reasons": risk.reasons + [reason]})
    return risk.model_copy(update={"approved": False, "action": "reject", "max_position_usd": 0.0,
                                   "size_multiplier": 0.0, "reasons": [reason] + risk.reasons})


def _choose_instrument(item: TrackedItem, scope_instruments: list[str], exposures: list[Exposure]) -> str:
    if item.kind == "instrument" and item.ref in INSTRUMENTS:
        return item.ref
    first = [x for x in exposures if x.order == 1 and x.target in INSTRUMENTS and x.direction != "ambiguous"]
    if first:
        tradable = [x for x in first if INSTRUMENTS[x.target].asset_class.value in ("commodity", "crypto", "etf")]
        return max(tradable or first, key=lambda x: x.magnitude).target
    return scope_instruments[0] if scope_instruments else "CL"


def _headline(instrument, direction, conf, theses, obs, risk, mk, events) -> str:
    name = INSTRUMENTS[instrument].name if instrument in INSTRUMENTS else instrument
    parts = []
    if events:
        parts.append(f"Lead signal: {events[0].title} ({events[0].source.name}).")
    else:
        parts.append(f"No detected event has a mapped causal path to {name}.")
    sat = [o for o in obs if o.status == "observed"]
    if sat:
        parts.append(f"Satellite confidence {max(o.confidence for o in sat):.0%} "
                     f"({sat[0].method}, {sat[0].tanks_measured} tanks).")
    elif obs:
        parts.append(f"Satellite evidence {obs[0].status} ({obs[0].method}): {(obs[0].caveats or [''])[0][:120]}")
    stance = {"long": "bullish", "short": "bearish", "flat": "neutral"}[direction]
    bull = next((t for t in theses if t.stance == "bullish"), None)
    bear = next((t for t in theses if t.stance == "bearish"), None)
    con = next((t for t in theses if t.stance == "contrarian"), None)
    parts.append(f"{name} thesis is {stance} (bull {bull.strength:.2f} / bear {bear.strength:.2f}; "
                 f"contrarian {con.strength:.2f}). Overall confidence {conf:.0%}.")
    if mk and mk.priced_in is not None:
        parts.append(f"Market has priced ~{mk.priced_in:.0%} of the expected move.")
    btc = [c for c in (mk.related.items() if mk else []) if c[0] == "BTC"]
    if btc and instrument != "BTC":
        parts.append(f"BTC link {'unclear' if abs(btc[0][1]) < 0.3 else 'material'} (60d corr {btc[0][1]:+.2f}).")
    parts.append(f"Risk Guardian: {risk.action.upper()} — {risk.reasons[0] if risk.reasons else ''}")
    return " ".join(parts)


async def run_oracle_for_text(text: str, requested_by: str) -> OracleRun:
    """Resolve free text (from ASI:One chat) to a tracked focus and run."""
    t = text.lower()
    item = None
    for a in ASSETS.values():
        if a.name.lower().split(" ")[0] in t and len(a.name.split(" ")[0]) > 4:
            item = TrackedItem(id=f"adhoc:{a.id}", kind="asset", ref=a.id, label=a.name)
            break
    if not item:
        from ..agents.run import _find_symbols
        sym = _find_symbols(text)[0]
        item = TrackedItem(id=f"adhoc:{sym}", kind="instrument", ref=sym, label=INSTRUMENTS[sym].name)
    return await run_oracle(item, requested_by)


_ = SourceRef
