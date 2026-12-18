"""National infrastructure registry: regions, assets, commodities, instruments.

Asset metadata is curated from public sources (EIA facility data, operator
public disclosures). Coordinates are approximate facility centroids, suitable
for event proximity matching and imagery bounding boxes. Adding a new asset
type or asset requires only a new entry here — the pipeline is type-agnostic.
"""

from __future__ import annotations

import math

from ..schemas import AssetClass, AssetType, GeoAsset, GeoPoint, Instrument, Region, SourceRef

_REG_SRC = SourceRef(
    provider="blackstar_registry",
    name="Blackstar infrastructure registry (curated from EIA & operator public data)",
    url="https://www.eia.gov/state/maps.php",
    quality=0.8,
    mode="delayed",
    license_note="Facility locations are public; coordinates approximate.",
)

# EIA PADD regions (petroleum) — the backbone for oil & product flows.
REGIONS: dict[str, Region] = {
    r.id: r
    for r in [
        Region(id="east_coast", name="East Coast (PADD 1)", padd="1", iso="PJM/NYISO/ISO-NE",
               states=["CT", "ME", "MA", "NH", "RI", "VT", "DE", "DC", "MD", "NJ", "NY", "PA",
                       "FL", "GA", "NC", "SC", "VA", "WV"]),
        Region(id="midwest", name="Midwest (PADD 2)", padd="2", iso="MISO/SPP/PJM",
               states=["IL", "IN", "IA", "KS", "KY", "MI", "MN", "MO", "NE", "ND", "SD", "OH",
                       "OK", "TN", "WI"]),
        Region(id="gulf_coast", name="Gulf Coast (PADD 3)", padd="3", iso="ERCOT/MISO",
               states=["AL", "AR", "LA", "MS", "NM", "TX"]),
        Region(id="rockies", name="Rocky Mountain (PADD 4)", padd="4", iso="WECC",
               states=["CO", "ID", "MT", "UT", "WY"]),
        Region(id="west_coast", name="West Coast (PADD 5)", padd="5", iso="CAISO/WECC",
               states=["AK", "AZ", "CA", "HI", "NV", "OR", "WA"]),
    ]
}

STATE_TO_REGION = {s: r.id for r in REGIONS.values() for s in r.states}


def _bbox(lat: float, lon: float, km: float) -> tuple[float, float, float, float]:
    dlat = km / 111.0
    dlon = km / (111.0 * math.cos(math.radians(lat)))
    return (round(lon - dlon, 5), round(lat - dlat, 5), round(lon + dlon, 5), round(lat + dlat, 5))


def _a(id, name, type_, lat, lon, state, commodities, tickers=(), operator=None, capacity=None,
       notes=None, bbox_km=1.5) -> GeoAsset:
    return GeoAsset(
        id=id, name=name, type=type_, location=GeoPoint(lat=lat, lon=lon), state=state,
        region=STATE_TO_REGION[state], operator=operator, capacity=capacity,
        commodities=list(commodities), tickers=list(tickers), notes=notes, source=_REG_SRC,
        bbox=_bbox(lat, lon, bbox_km),
    )


T = AssetType
ASSETS: dict[str, GeoAsset] = {
    a.id: a
    for a in [
        # --- Crude storage (floating-roof tank farms) — flagship orbital use case
        _a("cushing_ok", "Cushing Hub tank farms", T.oil_storage, 35.9550, -96.7470, "OK",
           ["crude_wti"], ["PAA", "ENB", "MMP"], "Multiple (Enbridge, Plains, Magellan…)",
           "~94 mmbbl working capacity (EIA)", "NYMEX WTI delivery point", bbox_km=3.0),
        _a("houston_storage", "Houston / Ship Channel crude storage", T.oil_storage, 29.7280, -95.1300,
           "TX", ["crude_wti", "gasoline", "diesel"], ["KMI", "ENB"], "Multiple", None, bbox_km=3.0),
        _a("st_james_la", "St. James terminal complex", T.oil_storage, 30.0130, -90.8640, "LA",
           ["crude_wti"], ["PAA", "ENB"], "Multiple", "Gulf Coast crude hub (LLS pricing)"),
        _a("midland_tx", "Midland / Permian crude storage", T.oil_storage, 31.9500, -102.0800, "TX",
           ["crude_wti"], ["PAA", "OXY"], "Multiple", "Permian gathering hub", bbox_km=3.0),
        _a("patoka_il", "Patoka terminal hub", T.oil_storage, 38.7550, -89.0980, "IL", ["crude_wti"],
           ["ENB", "MPLX"], "Multiple", "Midwest crude hub"),
        _a("corpus_storage", "Corpus Christi crude export terminals", T.oil_storage, 27.8130, -97.4200,
           "TX", ["crude_wti"], ["ENB", "PAA"], "Multiple", "Largest US crude export port"),
        # --- Refineries
        _a("port_arthur_refinery", "Motiva Port Arthur refinery", T.refinery, 29.8850, -93.9580, "TX",
           ["crude_wti", "gasoline", "diesel"], ["VLO", "MPC", "PSX"], "Motiva", "~630 kb/d (largest US)"),
        _a("galveston_bay_refinery", "Marathon Galveston Bay refinery", T.refinery, 29.3750, -94.9300, "TX",
           ["crude_wti", "gasoline", "diesel"], ["MPC"], "Marathon Petroleum", "~630 kb/d"),
        _a("baytown_refinery", "ExxonMobil Baytown refinery", T.refinery, 29.7500, -95.0100, "TX",
           ["crude_wti", "gasoline", "diesel"], ["XOM"], "ExxonMobil", "~560 kb/d"),
        _a("garyville_refinery", "Marathon Garyville refinery", T.refinery, 30.0620, -90.6200, "LA",
           ["crude_wti", "gasoline", "diesel"], ["MPC"], "Marathon Petroleum", "~600 kb/d"),
        _a("baton_rouge_refinery", "ExxonMobil Baton Rouge refinery", T.refinery, 30.4900, -91.1800, "LA",
           ["crude_wti", "gasoline", "diesel"], ["XOM"], "ExxonMobil", "~520 kb/d"),
        _a("whiting_refinery", "BP Whiting refinery", T.refinery, 41.6700, -87.4800, "IN",
           ["crude_wti", "gasoline", "diesel"], ["BP"], "BP", "~435 kb/d (largest Midwest)"),
        _a("richmond_refinery", "Chevron Richmond refinery", T.refinery, 37.9300, -122.3900, "CA",
           ["crude_wti", "gasoline"], ["CVX"], "Chevron", "~245 kb/d"),
        # --- LNG export
        _a("sabine_pass_lng", "Sabine Pass LNG", T.lng_terminal, 29.7400, -93.8700, "LA", ["natgas", "lng"],
           ["LNG"], "Cheniere", "~30 mtpa"),
        _a("corpus_lng", "Corpus Christi LNG", T.lng_terminal, 27.8850, -97.2700, "TX", ["natgas", "lng"],
           ["LNG"], "Cheniere", "~25 mtpa"),
        _a("freeport_lng", "Freeport LNG", T.lng_terminal, 28.9850, -95.3100, "TX", ["natgas", "lng"], [],
           "Freeport LNG", "~15 mtpa"),
        _a("cameron_lng", "Cameron LNG", T.lng_terminal, 30.0400, -93.3300, "LA", ["natgas", "lng"],
           ["SRE"], "Sempra", "~12 mtpa"),
        _a("plaquemines_lng", "Plaquemines LNG", T.lng_terminal, 29.6100, -89.9200, "LA", ["natgas", "lng"],
           ["VG"], "Venture Global", "~20 mtpa"),
        # --- Gas hubs & pipelines
        _a("henry_hub", "Henry Hub (Erath, LA)", T.gas_hub, 29.9600, -92.0300, "LA", ["natgas"], [],
           "Sabine Pipe Line", "NYMEX natural gas delivery point"),
        _a("waha_hub", "Waha Hub (Permian gas)", T.gas_hub, 31.2300, -103.1500, "TX", ["natgas"],
           ["KMI", "ET"], None, "Permian gas pricing point"),
        _a("colonial_origin", "Colonial Pipeline origin (Pasadena, TX)", T.pipeline_hub, 29.6900, -95.1900,
           "TX", ["gasoline", "diesel"], [], "Colonial Pipeline Co.", "~2.5 mb/d Houston→Linden NJ"),
        # --- Ports
        _a("port_houston", "Port of Houston", T.port, 29.7300, -95.2700, "TX",
           ["crude_wti", "gasoline", "diesel"], [], "Port Houston"),
        _a("port_la_lb", "Ports of Los Angeles / Long Beach", T.port, 33.7500, -118.2200, "CA",
           ["containers"], ["ZIM", "MATX"], None, "~40% of US container imports"),
        _a("port_south_la", "Port of South Louisiana", T.port, 30.0500, -90.6000, "LA",
           ["corn", "soybeans", "crude_wti"], ["ADM", "BG"], None, "Largest US grain export port"),
        _a("port_nynj", "Port of New York & New Jersey", T.port, 40.6700, -74.1500, "NJ",
           ["containers", "gasoline"], [], None),
        # --- Power & grid
        _a("ercot", "ERCOT grid (Texas)", T.grid_region, 30.2700, -97.7400, "TX", ["power", "natgas"],
           ["VST", "NRG", "CEG"], "ERCOT", "Isolated grid; winter/summer stress", bbox_km=50),
        _a("pjm", "PJM Interconnection", T.grid_region, 39.9500, -77.5000, "PA", ["power", "natgas"],
           ["CEG", "EXC", "VST"], "PJM", "Largest US RTO", bbox_km=50),
        _a("caiso", "CAISO grid (California)", T.grid_region, 37.3000, -120.5000, "CA", ["power", "natgas"],
           ["PCG", "EIX"], "CAISO", None, bbox_km=50),
        _a("nova_datacenters", "Northern Virginia data-center cluster", T.data_center, 39.0400, -77.4900, "VA",
           ["power"], ["EQIX", "DLR", "D"], None, "Largest global data-center market; load growth"),
        # --- Mines & agriculture
        _a("bingham_canyon", "Bingham Canyon copper mine", T.mine, 40.5230, -112.1510, "UT", ["copper"],
           ["RIO"], "Rio Tinto Kennecott", None, bbox_km=4),
        _a("morenci_mine", "Morenci copper mine", T.mine, 33.0800, -109.3600, "AZ", ["copper"], ["FCX"],
           "Freeport-McMoRan", "Largest US copper mine", bbox_km=4),
        _a("corn_belt_ia", "Corn Belt (Iowa)", T.agriculture, 42.0000, -93.5000, "IA", ["corn", "soybeans"],
           ["ADM", "DE", "CTVA"], None, None, bbox_km=100),
        _a("wheat_ks", "Hard red winter wheat belt (Kansas)", T.agriculture, 38.5000, -98.5000, "KS",
           ["wheat"], ["ADM", "BG"], None, None, bbox_km=100),
        _a("west_tx_wind", "West Texas wind corridor", T.renewable, 32.4000, -100.4000, "TX", ["power"],
           ["NEE"], None, None, bbox_km=60),
    ]
}

COMMODITIES: dict[str, dict] = {
    "crude_wti": {"name": "WTI crude oil", "instruments": ["CL", "USO", "XLE", "XOP"]},
    "gasoline": {"name": "RBOB gasoline", "instruments": ["RB", "UGA"]},
    "diesel": {"name": "ULSD / heating oil", "instruments": ["HO"]},
    "natgas": {"name": "Natural gas (Henry Hub)", "instruments": ["NG", "UNG"]},
    "lng": {"name": "LNG exports", "instruments": ["LNG", "NG"]},
    "power": {"name": "Electric power", "instruments": ["XLU", "VST", "CEG"]},
    "copper": {"name": "Copper", "instruments": ["HG", "FCX", "CPER"]},
    "corn": {"name": "Corn", "instruments": ["ZC", "CORN"]},
    "soybeans": {"name": "Soybeans", "instruments": ["ZS", "SOYB"]},
    "wheat": {"name": "Wheat", "instruments": ["ZW", "WEAT"]},
    "gold": {"name": "Gold", "instruments": ["GC", "GLD"]},
    "containers": {"name": "Container freight", "instruments": ["ZIM", "MATX"]},
}


def _i(symbol, name, ac, commodities=(), proxy_for=None, **provider_symbols) -> Instrument:
    return Instrument(symbol=symbol, name=name, asset_class=ac, commodities=list(commodities),
                      proxy_for=proxy_for, provider_symbols=provider_symbols)


A = AssetClass
INSTRUMENTS: dict[str, Instrument] = {
    i.symbol: i
    for i in [
        # Futures — quotes via opt-in Yahoo adapter; EIA provides official daily spot (delayed)
        _i("CL", "WTI crude front-month", A.commodity, ["crude_wti"], yahoo="CL=F", eia="RWTC"),
        _i("BZ", "Brent crude front-month", A.commodity, ["crude_wti"], yahoo="BZ=F", eia="RBRTE"),
        _i("NG", "Henry Hub natural gas front-month", A.commodity, ["natgas"], yahoo="NG=F", eia="RNGWHHD"),
        _i("RB", "RBOB gasoline front-month", A.commodity, ["gasoline"], yahoo="RB=F"),
        _i("HO", "ULSD / heating oil front-month", A.commodity, ["diesel"], yahoo="HO=F"),
        _i("GC", "Gold front-month", A.commodity, ["gold"], yahoo="GC=F"),
        _i("HG", "Copper front-month", A.commodity, ["copper"], yahoo="HG=F"),
        _i("ZC", "Corn front-month", A.commodity, ["corn"], yahoo="ZC=F"),
        _i("ZW", "Wheat front-month", A.commodity, ["wheat"], yahoo="ZW=F"),
        _i("ZS", "Soybean front-month", A.commodity, ["soybeans"], yahoo="ZS=F"),
        # ETFs (tradable proxies; real-time via Finnhub free tier)
        _i("USO", "United States Oil Fund", A.etf, ["crude_wti"], "CL", finnhub="USO", yahoo="USO"),
        _i("UNG", "United States Natural Gas Fund", A.etf, ["natgas"], "NG", finnhub="UNG", yahoo="UNG"),
        _i("UGA", "United States Gasoline Fund", A.etf, ["gasoline"], "RB", finnhub="UGA", yahoo="UGA"),
        _i("XLE", "Energy Select Sector SPDR", A.etf, ["crude_wti", "natgas"], finnhub="XLE", yahoo="XLE"),
        _i("XOP", "SPDR S&P Oil & Gas E&P", A.etf, ["crude_wti"], finnhub="XOP", yahoo="XOP"),
        _i("XLU", "Utilities Select Sector SPDR", A.etf, ["power"], finnhub="XLU", yahoo="XLU"),
        _i("GLD", "SPDR Gold Shares", A.etf, ["gold"], "GC", finnhub="GLD", yahoo="GLD"),
        _i("CPER", "US Copper Index Fund", A.etf, ["copper"], "HG", finnhub="CPER", yahoo="CPER"),
        _i("CORN", "Teucrium Corn Fund", A.etf, ["corn"], "ZC", finnhub="CORN", yahoo="CORN"),
        _i("WEAT", "Teucrium Wheat Fund", A.etf, ["wheat"], "ZW", finnhub="WEAT", yahoo="WEAT"),
        _i("SOYB", "Teucrium Soybean Fund", A.etf, ["soybeans"], "ZS", finnhub="SOYB", yahoo="SOYB"),
        _i("SPY", "SPDR S&P 500", A.index, finnhub="SPY", yahoo="SPY"),
        _i("QQQ", "Invesco QQQ (Nasdaq-100)", A.index, finnhub="QQQ", yahoo="QQQ"),
        _i("UUP", "Invesco US Dollar Index Bullish", A.fx, proxy_for="DXY", finnhub="UUP", yahoo="UUP"),
        _i("VIX", "CBOE Volatility Index", A.volatility, yahoo="^VIX"),
        # Equities
        *[_i(t, n, A.equity, c, finnhub=t, yahoo=t) for t, n, c in [
            ("XOM", "ExxonMobil", ["crude_wti"]), ("CVX", "Chevron", ["crude_wti"]),
            ("OXY", "Occidental Petroleum", ["crude_wti"]), ("COP", "ConocoPhillips", ["crude_wti"]),
            ("VLO", "Valero Energy", ["gasoline", "diesel"]), ("MPC", "Marathon Petroleum", ["gasoline", "diesel"]),
            ("PSX", "Phillips 66", ["gasoline", "diesel"]), ("LNG", "Cheniere Energy", ["lng", "natgas"]),
            ("FCX", "Freeport-McMoRan", ["copper"]), ("VST", "Vistra", ["power"]),
            ("CEG", "Constellation Energy", ["power"]), ("NRG", "NRG Energy", ["power"]),
            ("ADM", "Archer-Daniels-Midland", ["corn", "soybeans", "wheat"]),
            ("KMI", "Kinder Morgan", ["natgas"]), ("PAA", "Plains All American", ["crude_wti"]),
        ]],
        # Crypto (Coinbase public market data; Riverbit/1024EX testnet perps for execution)
        _i("BTC", "Bitcoin", A.crypto, coinbase="BTC-USD", riverbit="BTC-USD", onex="BTC-USD", yahoo="BTC-USD"),
        _i("ETH", "Ethereum", A.crypto, coinbase="ETH-USD", riverbit="ETH-USD", onex="ETH-USD", yahoo="ETH-USD"),
        _i("SOL", "Solana", A.crypto, coinbase="SOL-USD", riverbit="SOL-USD", onex="SOL-USD", yahoo="SOL-USD"),
    ]
}


def haversine_km(a: GeoPoint, b: GeoPoint) -> float:
    r = 6371.0
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def assets_near(point: GeoPoint, radius_km: float) -> list[tuple[GeoAsset, float]]:
    out = [(a, haversine_km(point, a.location)) for a in ASSETS.values()]
    return sorted([x for x in out if x[1] <= radius_km], key=lambda x: x[1])


def assets_in_states(states: list[str]) -> list[GeoAsset]:
    s = set(states)
    return [a for a in ASSETS.values() if a.state in s]
