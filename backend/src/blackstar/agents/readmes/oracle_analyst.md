# Blackstar Oracle Analyst

**Role:** Bull/bear thesis · part of **Blackstar**, a US Earth-to-market intelligence system that links physical-world
activity (satellite/aerial imagery, EIA inventories, NOAA alerts, USGS quakes, NASA fires, public news, SEC filings)
to oil, gas, power, equities, crypto and prediction markets.

## What it does
Builds the strongest evidence-cited bullish and bearish cases for an instrument from Blackstar's evidence bundle (events, news, satellite, exposures, market).

## Input
An instrument or asset to analyse end-to-end.

## Output
Plain-text, source-attributed analysis. Every number carries its provider and timestamp; unavailable providers are
stated explicitly (never filled in). Confidence values are computed from evidence, not asserted.

## Example prompts
- Bull and bear case for WTI this week

## Data sources
USGS Earthquake Hazards · NOAA/NWS alerts · NASA FIRMS · US EIA API v2 · USDA NAIP aerial imagery (Planetary Computer) ·
Copernicus Sentinel-2 · Umbra open SAR · GDELT · SEC EDGAR · Coinbase · Finnhub · 1024EX / Riverbit testnets.

## Safety
Analysis only. Execution is testnet/paper, capped, gated by the Risk Guardian and held for human review.

Tags: commodities, oil, natural gas, satellite, alternative data, energy, trading, risk, macro, crypto, US
