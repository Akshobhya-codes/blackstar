# Blackstar Risk Guardian

**Role:** Risk control · part of **Blackstar**, a US Earth-to-market intelligence system that links physical-world
activity (satellite/aerial imagery, EIA inventories, NOAA alerts, USGS quakes, NASA fires, public news, SEC filings)
to oil, gas, power, equities, crypto and prediction markets.

## What it does
Deterministic pre-trade risk gate: evaluates confidence, disagreement, source and image quality, volatility, leverage, position size, max loss and liquidity. Can shrink or veto any trade; never enlarges one. Outputs trade / wait / hedge / alert / reject with reasons.

## Input
A proposed trade and instrument; Blackstar evaluates it against live evidence.

## Output
Plain-text, source-attributed analysis. Every number carries its provider and timestamp; unavailable providers are
stated explicitly (never filled in). Confidence values are computed from evidence, not asserted.

## Example prompts
- Risk check: long CL $100 at 2x with confidence 0.65

## Data sources
USGS Earthquake Hazards · NOAA/NWS alerts · NASA FIRMS · US EIA API v2 · USDA NAIP aerial imagery (Planetary Computer) ·
Copernicus Sentinel-2 · Umbra open SAR · GDELT · SEC EDGAR · Coinbase · Finnhub · 1024EX / Riverbit testnets.

## Safety
Analysis only. Execution is testnet/paper, capped, gated by the Risk Guardian and held for human review.

Tags: commodities, oil, natural gas, satellite, alternative data, energy, trading, risk, macro, crypto, US
