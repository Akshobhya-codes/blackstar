"""Agent catalogue + role dispatch. Shared by the uAgent processes and the backend bus."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from ..config import get_settings
from ..reasoning import roles


@dataclass(frozen=True)
class AgentSpec:
    id: str
    name: str
    handle: str
    role: str
    description: str
    offset: int  # port offset from AGENTS_BASE_PORT
    starter_prompts: tuple[str, ...]

    @property
    def port(self) -> int:
        return get_settings().agents_base_port + self.offset

    @property
    def seed(self) -> str:
        prefix = get_settings().agent_seed_prefix
        if not prefix:
            raise RuntimeError("AGENT_SEED_PREFIX is not set; refusing to create agents with unstable addresses")
        return hashlib.sha256(f"{prefix}:{self.id}".encode()).hexdigest()


AGENTS: dict[str, AgentSpec] = {a.id: a for a in [
    AgentSpec("orbital_sentinel", "Blackstar Orbital Sentinel", "blackstar-orbital-sentinel", "Satellite intelligence",
              "Finds and compares satellite/aerial imagery of US energy infrastructure (Cushing, Gulf Coast, Permian "
              "storage), detects floating-roof tanks, measures roof-shadow geometry to estimate fill and inventory "
              "change, and reports image quality, cloud cover, resolution limits and confidence.", 0,
              ("What does satellite imagery show at Cushing?", "Orbital check on Houston crude storage",
               "Can you measure tank fill at Midland?")),
    AgentSpec("news_intel", "Blackstar News Intelligence", "blackstar-news-intel", "News & official releases",
              "Ingests public headlines (GDELT, search) and official filings (SEC EDGAR), removes duplicates, "
              "clusters stories, classifies event type, extracts US locations/assets/commodities/tickers, measures "
              "news velocity and returns source-attributed summaries. Headlines and metadata only.", 1,
              ("What's moving crude oil today?", "News on natural gas and LNG exports", "Latest on Bitcoin and macro")),
    AgentSpec("shock_mapper", "Blackstar National Shock Mapper", "blackstar-shock-mapper", "Event → market mapping",
              "Maps US physical events (earthquakes, NOAA alerts, wildfires, EIA inventory surprises) onto an "
              "infrastructure dependency graph — refineries, tank farms, LNG terminals, gas hubs, grids, ports, mines "
              "— and returns first- and second-order exposures for commodities, sectors, equities and crypto.", 2,
              ("What markets are exposed to current Texas weather alerts?", "Map today's US shocks to oil and gas",
               "Is any refinery near a recent earthquake?")),
    AgentSpec("cross_asset", "Blackstar Cross-Asset Analyst", "blackstar-cross-asset", "Market reaction analysis",
              "Compares market reactions across oil, gas, energy equities, Bitcoin, Ethereum, gold, the dollar and "
              "indices: realized volatility, move since an event, z-score, priced-in estimate and rolling "
              "correlations, with notes on whether a relationship is meaningful in the current regime.", 3,
              ("How correlated is Bitcoin with crude right now?", "Has the oil move been priced in?",
               "Cross-asset check on natural gas")),
    AgentSpec("oracle_analyst", "Blackstar Oracle Analyst", "blackstar-oracle-analyst", "Bull/bear thesis",
              "Builds the strongest evidence-cited bullish and bearish cases for an instrument from Blackstar's "
              "evidence bundle (events, news, satellite, exposures, market).", 4,
              ("Bull and bear case for WTI this week",)),
    AgentSpec("contrarian", "Blackstar Contrarian", "blackstar-contrarian", "Thesis falsification",
              "Tries to disprove a market thesis: stale or duplicate news, weak sources, satellite artifacts "
              "(cloud, resolution, shadows), already-priced moves, low liquidity, contradictory market behaviour.", 5,
              ("Challenge: oil is bullish because Cushing inventories fell",)),
    AgentSpec("risk_guardian", "Blackstar Risk Guardian", "blackstar-risk-guardian", "Risk control",
              "Deterministic pre-trade risk gate: evaluates confidence, disagreement, source and image quality, "
              "volatility, leverage, position size, max loss and liquidity. Can shrink or veto any trade; never "
              "enlarges one. Outputs trade / wait / hedge / alert / reject with reasons.", 6,
              ("Risk check: long CL $100 at 2x with confidence 0.65",)),
    AgentSpec("execution", "Blackstar Execution", "blackstar-execution", "Testnet execution",
              "Routes Risk-Guardian-approved, capped orders to 1024EX or Riverbit testnets (or paper). Every order "
              "is logged and held for manual review before submission.", 7, ("Show pending orders",)),
]}


async def dispatch(role: str, payload: dict) -> dict:
    """Execute a role locally. This is the single implementation behind every transport."""
    p = payload
    if role == "orbital_sentinel":
        return await roles.orbital_sentinel(p["asset_id"])
    if role == "news_intel":
        return await roles.news_intelligence(p.get("keywords", []), p.get("tickers", []), p.get("timespan", "3d"),
                                             p.get("summarize", True))
    if role == "detect":
        return await roles.detect_events(p.get("states", []), p.get("commodities", []), p.get("assets", []))
    if role == "shock_mapper":
        return roles.shock_mapper(p["events"])
    if role == "cross_asset":
        return await roles.cross_asset(p["symbols"], p.get("event_time"), p.get("expected", {}))
    if role == "oracle_analyst":
        bull, bear = p["instrument"], p["instrument"]
        import asyncio
        b, s = await asyncio.gather(roles.thesis("bullish", bull, p["evidence"]),
                                    roles.thesis("bearish", bear, p["evidence"]))
        return {"theses": [b, s]}
    if role == "contrarian":
        return await roles.contrarian(p["instrument"], p["evidence"], p["leading"])
    if role == "risk_guardian":
        return roles.risk_guardian(p["instrument"], p["direction"], p["confidence"], p.get("breakdown", {}),
                                   p.get("market"), p.get("theses", []), p.get("observations", []),
                                   p.get("venue_available", False))
    if role == "execution":
        from ..execution.venues import build_order
        rec = build_order(p["run_id"], p["instrument"], p["direction"], p["notional_usd"], p["leverage"])
        return rec.model_dump(mode="json")
    raise KeyError(f"unknown role {role}")


ROLE_AGENT = {"detect": "shock_mapper"}  # detection is performed by the Shock Mapper agent
