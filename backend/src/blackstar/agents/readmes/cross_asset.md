# Blackstar Cross-Asset Analyst

**Role:** Market reaction analysis · part of **Blackstar**, a US Earth-to-market intelligence system that links physical-world
activity (satellite/aerial imagery, EIA inventories, NOAA alerts, USGS quakes, NASA fires, public news, SEC filings)
to oil, gas, power, equities, crypto and prediction markets.

## What it does
Compares market reactions across oil, gas, energy equities, Bitcoin, Ethereum, gold, the dollar and indices: realized volatility, move since an event, z-score, priced-in estimate and rolling correlations, with notes on whether a relationship is meaningful in the current regime.

## Input
Instruments by name or symbol (CL, NG, BTC, ETH, XLE, SPY, GC…).

## Output
Plain-text, source-attributed analysis. Every number carries its provider and timestamp; unavailable providers are
stated explicitly (never filled in). Confidence values are computed from evidence, not asserted.

## Example prompts
- How correlated is Bitcoin with crude right now?
- Has the oil move been priced in?
- Cross-asset check on natural gas

## Data sources
USGS Earthquake Hazards · NOAA/NWS alerts · NASA FIRMS · US EIA API v2 · USDA NAIP aerial imagery (Planetary Computer) ·
Copernicus Sentinel-2 · Umbra open SAR · GDELT · SEC EDGAR · Coinbase · Finnhub · 1024EX / Riverbit testnets.

## Safety
Analysis only. Execution is testnet/paper, capped, gated by the Risk Guardian and held for human review.

Tags: commodities, oil, natural gas, satellite, alternative data, energy, trading, risk, macro, crypto, US
