# Blackstar

Blackstar is an intelligence system for the United States that links what happens in the physical world to financial markets. It watches satellite and aerial imagery, EIA inventories, NOAA alerts, USGS earthquakes, NASA fire detections, public news and SEC filings. It maps each event onto US energy infrastructure, and a team of Fetch.ai agents then argues bull, bear and contrarian cases. A Risk Guardian gates every decision before any capped testnet order is drafted.

It has two layers that form one pipeline:

- **Black Swan** detects unusual events.
- **Oracle** decides what the market impact means and whether to trade, wait, hedge, alert or reject.

## Pipeline

Each tracked item, such as Cushing, CL, BTC or the Gulf Coast, triggers one run:

1. **Detect.** The Shock Mapper agent scans USGS, NWS, FIRMS and EIA for unusual events in scope.
2. **Gather evidence.** The News Intelligence agent collects GDELT and Serper headlines and SEC EDGAR filings. The Orbital Sentinel agent checks satellite and aerial imagery of the affected assets.
3. **Map exposure.** The Shock Mapper links each event to infrastructure, to supply and demand, and to first- and second-order market exposures.
4. **Check the market.** The Cross-Asset agent measures volatility, the move since the event, its z-score, how much is already priced in, and correlations.
5. **Build theses.** The Oracle Analyst writes the bull and bear cases. The Contrarian then tries to falsify the leading case.
6. **Score confidence.** A weighted geometric mean combines source quality, event-specific corroboration, freshness, agreement, how much is already priced in, impact strength and satellite confidence.
7. **Gate risk.** The Risk Guardian is deterministic. It can shrink or veto a trade but never enlarge one.
8. **Decide.** The output is trade, wait, hedge, alert or reject, with a plain-English headline.
9. **Execute.** The Execution agent drafts a capped order and holds it for human review. Orders go to paper, the 1024EX testnet or the Riverbit testnet.

Every step becomes a node in the **evidence graph**, carrying its source, provider, mode (live, delayed, cached or fixture) and timestamps. If a provider has no key, the terminal shows it as unconfigured. Nothing is filled in to cover the gap.

## Satellite method: the resolution ladder

Floating-roof tank fill is estimated as `f = 1 − L_inner / L_outer`. These are the roof and wall shadow lengths, and the formula holds regardless of sun angle and tank height. Measuring those shadows needs imagery finer than about 2 m per pixel, so Blackstar uses a ladder of sources:

| Tier | Source | Resolution | Role |
|---|---|---|---|
| 1 | USDA NAIP aerial imagery (public domain, via Planetary Computer) | 0.3–0.6 m | Real per-tank shadow measurement on each flight date. Also produces the tank geometry registry. |
| 2 | Copernicus Sentinel-2 | 10 m, about every 5 days | Experimental sub-pixel unmixing that uses the NAIP tank geometry. It refuses to estimate when the sun angle or clouds make it unreliable. |
| 3 | Umbra open SAR (CC BY 4.0) | under 1 m, sees through cloud | Coverage discovery. |
| 4 | Licensed high-resolution imagery or upload | at most 2 m | Full measurement. |

Satellite confidence is calibrated against EIA's weekly Cushing stocks on matching dates, so it comes from measured error rather than a fixed constant.

## Run

```bash
cp .env.example .env            # add keys; AGENT_SEED_PREFIX must be a long random secret
cd backend && uv sync
uv run blackstar-agents         # 8 uAgents on ports 8101–8108 (chat protocol + mailbox + REST)
uv run blackstar-api            # API on :8800
cd ../frontend && npm install && npm run dev   # terminal on :5173
```

To register the agents, open each link in `AGENT_LINKS.md` while logged in to Agentverse, then choose Connect and then Mailbox.

## Agents (Fetch.ai uAgents)

Orbital Sentinel · News Intelligence · National Shock Mapper · Cross-Asset Analyst · Oracle Analyst · Contrarian · Risk Guardian · Execution.

All of them speak the Agent Chat Protocol, so they can be found on ASI:One. The backend calls them over each agent's REST endpoint. If an agent is offline, the backend runs the same code in-process, and the Agent Desk labels the transport so you can tell which happened.

## Marketplace

Creations bought on the marketplace are recorded in `marketplace.json` with their creators. That file stays empty until a real purchase is made. See `backend/src/blackstar/marketplace/registry.py`.

## Safety

- Execution defaults to paper.
- Testnet runs require `EXECUTION_MODE=testnet`.
- Production requires both `EXECUTION_MODE=production` and `ALLOW_PRODUCTION=true`.
- Every order is clamped to the `RISK_MAX_*` limits and held as `pending_review` until a human approves it.
- Every action is written to the audit log.

## Marketplace creations used (credits)

Recorded in `marketplace.json`. Only entries marked `purchased` are ever called. They are **advisory**: they can add evidence or block a trade, but never approve or enlarge one.

| Creation | Creator | How Blackstar uses it |
|---|---|---|
| [agentverse-call-adapter](https://github.com/AVemmos/sublet-skills/tree/main/agentverse-call-adapter) | tasos (AVemmos) | Kept unmodified in `backend/src/blackstar/marketplace/vendor/agent_call.py`. Its `ChatCaller` is how our uAgents call any bought agent over the Chat Protocol, and it routes replies so two agents never answer each other in a loop. |
| FactPulse Live Claim & Market Price Verifier | msmolkin | Our Cross-Asset uAgent asks FactPulse's uAgent, through the adapter, to check the live price behind each decision. Its HTTP API is the fallback. A CONTRADICTED verdict forces REJECT. |
| Current Weather Data (METAR) | dbakhru | Adds observed airport weather near the lead event as evidence. No score impact. |
| RiskGuard Perp Trade Firewall | clai74 | *(requested)* Second risk gate after our Risk Guardian. Can only veto. |
| SpreadHawk | rb_robbie99 | *(requested)* Checks BTC/ETH spreads across venues and flags stale quotes. Evidence only. |
