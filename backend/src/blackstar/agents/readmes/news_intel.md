# Blackstar News Intelligence

**Role:** News & official releases · part of **Blackstar**, a US Earth-to-market intelligence system that links physical-world
activity (satellite/aerial imagery, EIA inventories, NOAA alerts, USGS quakes, NASA fires, public news, SEC filings)
to oil, gas, power, equities, crypto and prediction markets.

## What it does
Ingests public headlines (GDELT, search) and official filings (SEC EDGAR), removes duplicates, clusters stories, classifies event type, extracts US locations/assets/commodities/tickers, measures news velocity and returns source-attributed summaries. Headlines and metadata only.

## Input
A topic or question (e.g. 'crude oil', 'LNG exports', 'Bitcoin').

## Output
Plain-text, source-attributed analysis. Every number carries its provider and timestamp; unavailable providers are
stated explicitly (never filled in). Confidence values are computed from evidence, not asserted.

## Example prompts
- What's moving crude oil today?
- News on natural gas and LNG exports
- Latest on Bitcoin and macro

## Data sources
USGS Earthquake Hazards · NOAA/NWS alerts · NASA FIRMS · US EIA API v2 · USDA NAIP aerial imagery (Planetary Computer) ·
Copernicus Sentinel-2 · Umbra open SAR · GDELT · SEC EDGAR · Coinbase · Finnhub · 1024EX / Riverbit testnets.

## Safety
Analysis only. Execution is testnet/paper, capped, gated by the Risk Guardian and held for human review.

Tags: commodities, oil, natural gas, satellite, alternative data, energy, trading, risk, macro, crypto, US
