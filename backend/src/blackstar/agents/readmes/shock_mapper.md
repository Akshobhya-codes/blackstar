# Blackstar National Shock Mapper

**Role:** Event → market mapping · part of **Blackstar**, a US Earth-to-market intelligence system that links physical-world
activity (satellite/aerial imagery, EIA inventories, NOAA alerts, USGS quakes, NASA fires, public news, SEC filings)
to oil, gas, power, equities, crypto and prediction markets.

## What it does
Maps US physical events (earthquakes, NOAA alerts, wildfires, EIA inventory surprises) onto an infrastructure dependency graph — refineries, tank farms, LNG terminals, gas hubs, grids, ports, mines — and returns first- and second-order exposures for commodities, sectors, equities and crypto.

## Input
A US place or question about current events (e.g. 'Texas', 'Gulf Coast refineries').

## Output
Plain-text, source-attributed analysis. Every number carries its provider and timestamp; unavailable providers are
stated explicitly (never filled in). Confidence values are computed from evidence, not asserted.

## Example prompts
- What markets are exposed to current Texas weather alerts?
- Map today's US shocks to oil and gas
- Is any refinery near a recent earthquake?

## Data sources
USGS Earthquake Hazards · NOAA/NWS alerts · NASA FIRMS · US EIA API v2 · USDA NAIP aerial imagery (Planetary Computer) ·
Copernicus Sentinel-2 · Umbra open SAR · GDELT · SEC EDGAR · Coinbase · Finnhub · 1024EX / Riverbit testnets.

## Safety
Analysis only. Execution is testnet/paper, capped, gated by the Risk Guardian and held for human review.

Tags: commodities, oil, natural gas, satellite, alternative data, energy, trading, risk, macro, crypto, US
