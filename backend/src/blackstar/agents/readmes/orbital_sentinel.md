# Blackstar Orbital Sentinel

**Role:** Satellite intelligence · part of **Blackstar**, a US Earth-to-market intelligence system that links physical-world
activity (satellite/aerial imagery, EIA inventories, NOAA alerts, USGS quakes, NASA fires, public news, SEC filings)
to oil, gas, power, equities, crypto and prediction markets.

## What it does
Finds and compares satellite/aerial imagery of US energy infrastructure (Cushing, Gulf Coast, Permian storage), detects floating-roof tanks, measures roof-shadow geometry to estimate fill and inventory change, and reports image quality, cloud cover, resolution limits and confidence.

## Input
An asset name (e.g. 'Cushing', 'Houston crude storage', 'Midland').

## Output
Plain-text, source-attributed analysis. Every number carries its provider and timestamp; unavailable providers are
stated explicitly (never filled in). Confidence values are computed from evidence, not asserted.

## Example prompts
- What does satellite imagery show at Cushing?
- Orbital check on Houston crude storage
- Can you measure tank fill at Midland?

## Data sources
USGS Earthquake Hazards · NOAA/NWS alerts · NASA FIRMS · US EIA API v2 · USDA NAIP aerial imagery (Planetary Computer) ·
Copernicus Sentinel-2 · Umbra open SAR · GDELT · SEC EDGAR · Coinbase · Finnhub · 1024EX / Riverbit testnets.

## Safety
Analysis only. Execution is testnet/paper, capped, gated by the Risk Guardian and held for human review.

Tags: commodities, oil, natural gas, satellite, alternative data, energy, trading, risk, macro, crypto, US
