"""Infrastructure → supply/demand → market dependency graph.

Each rule is an explicit, reviewable causal link. The National Shock Mapper
walks these rules for an event to produce first- and second-order exposures
with the full causal path recorded.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..geo.registry import ASSETS, COMMODITIES, assets_in_states, assets_near
from ..schemas import AssetType, Event, EventCategory, Exposure, GeoAsset

PHYSICAL = {EventCategory.earthquake, EventCategory.hurricane, EventCategory.flood, EventCategory.wildfire,
            EventCategory.winter_storm, EventCategory.heat, EventCategory.severe_weather,
            EventCategory.infrastructure_outage, EventCategory.supply_disruption}


def hazard_weight(e: Event, asset_type: AssetType) -> float:
    """How plausibly this hazard type disrupts this asset type (0..1). Freeze watches ≠ refinery outages."""
    name = str(e.raw.get("event") or e.title).lower()
    if e.category == EventCategory.winter_storm:
        if any(k in name for k in ("ice storm", "blizzard", "winter storm warning", "extreme cold", "hard freeze")):
            return 0.8 if asset_type in (AssetType.gas_hub, AssetType.grid_region, AssetType.refinery) else 0.5
        return 0.15 if asset_type not in (AssetType.agriculture,) else 0.6  # freeze watch/warning, wind chill
    if e.category == EventCategory.hurricane:
        return 1.0
    if e.category == EventCategory.flood:
        return 0.5 if asset_type in (AssetType.refinery, AssetType.port, AssetType.oil_storage) else 0.3
    if e.category == EventCategory.earthquake:
        mag = float(e.raw.get("mag", 0) or 0)
        return 0.05 if mag < 4.5 else 0.4 if mag < 5.5 else 0.9
    if e.category == EventCategory.wildfire:
        return 0.4
    if e.category == EventCategory.heat:
        return 0.8 if asset_type in (AssetType.grid_region, AssetType.data_center) else 0.15
    if e.category in (EventCategory.supply_disruption, EventCategory.infrastructure_outage):
        return 1.0
    return 0.3


def impact_radius_km(e: Event) -> float:
    if e.category == EventCategory.earthquake:
        mag = float(e.raw.get("mag", 4))
        return 15 * 2 ** max(0.0, mag - 4)  # M4 → 15 km, M6 → 60 km, M7 → 120 km
    return {EventCategory.hurricane: 250, EventCategory.wildfire: 40, EventCategory.flood: 60,
            EventCategory.winter_storm: 200, EventCategory.heat: 250}.get(e.category, 50)


def exposed_assets(e: Event) -> list[tuple[GeoAsset, float]]:
    """Assets within the event's impact radius (or in its states when no geometry)."""
    if e.category == EventCategory.inventory_report:
        comm = set(e.commodities)
        return [(a, 0.0) for a in ASSETS.values() if a.type == AssetType.oil_storage
                and comm & set(a.commodities) and (not e.states or a.state in e.states)]
    if e.location:
        hits = assets_near(e.location, impact_radius_km(e))
        if hits:
            return hits
    if e.states:
        return [(a, -1.0) for a in assets_in_states(e.states)
                if e.category in (EventCategory.winter_storm, EventCategory.heat, EventCategory.hurricane)
                or a.type in (AssetType.grid_region, AssetType.agriculture)]
    return []


@dataclass
class Link:
    asset_types: set[AssetType]
    categories: set[EventCategory]
    implication: str
    effects: list[tuple[str, str, str, float]]  # (target, target_type, direction, weight)


L = Link
T = AssetType
C = EventCategory
RULES: list[Link] = [
    L({T.refinery}, PHYSICAL, "Refinery run cuts / outage risk → less crude demand, tighter product supply",
      [("RB", "instrument", "up", 0.8), ("HO", "instrument", "up", 0.7), ("CL", "instrument", "down", 0.3),
       ("refiners", "sector", "ambiguous", 0.5)]),
    L({T.oil_storage, T.pipeline_hub}, PHYSICAL, "Hub/terminal disruption → local crude flow interruption",
      [("CL", "instrument", "up", 0.5), ("midstream", "sector", "down", 0.4)]),
    L({T.lng_terminal}, PHYSICAL, "LNG export outage → lower feedgas demand → more gas left in US",
      [("NG", "instrument", "down", 0.8), ("LNG", "equity", "down", 0.7)]),
    L({T.gas_hub}, {C.winter_storm, C.earthquake, C.hurricane, C.infrastructure_outage},
      "Production freeze-offs / hub disruption → gas supply loss",
      [("NG", "instrument", "up", 0.8), ("CL", "instrument", "up", 0.2)]),
    L({T.grid_region, T.data_center}, {C.winter_storm, C.heat}, "Demand spike → grid stress → more gas burn",
      [("power", "commodity", "up", 0.9), ("NG", "instrument", "up", 0.6), ("XLU", "instrument", "ambiguous", 0.4),
       ("VST", "equity", "up", 0.4)]),
    L({T.port}, PHYSICAL, "Port closure → export/import delays",
      [("CL", "instrument", "ambiguous", 0.3), ("containers", "commodity", "up", 0.5), ("ZC", "instrument", "down", 0.3)]),
    L({T.mine}, PHYSICAL, "Mine disruption → concentrate supply loss", [("HG", "instrument", "up", 0.6),
                                                                      ("FCX", "equity", "down", 0.4)]),
    L({T.agriculture}, {C.winter_storm, C.heat, C.flood, C.severe_weather}, "Crop stress → yield risk",
      [("ZC", "instrument", "up", 0.5), ("ZW", "instrument", "up", 0.5), ("ZS", "instrument", "up", 0.4)]),
    L({T.renewable}, {C.winter_storm, C.severe_weather, C.heat}, "Renewable output variability → gas backfill",
      [("NG", "instrument", "up", 0.3), ("power", "commodity", "up", 0.4)]),
]

INVENTORY_TARGETS = {
    "crude_wti": [("CL", "instrument", 1.0), ("USO", "instrument", 0.9), ("XLE", "instrument", 0.4)],
    "gasoline": [("RB", "instrument", 1.0)], "diesel": [("HO", "instrument", 1.0)],
    "natgas": [("NG", "instrument", 1.0), ("UNG", "instrument", 0.9)],
}

# Second-order links from a first-order instrument move. Crypto/macro links are explicitly regime-dependent.
SECOND_ORDER = {
    "CL": [("XLE", "instrument", "same", 0.6, "Energy equities track crude with beta < 1"),
           ("XOM", "equity", "same", 0.4, "Integrated majors' upstream earnings"),
           ("inflation_expectations", "macro", "same", 0.3, "Oil feeds headline CPI / breakevens"),
           ("BTC", "crypto", "ambiguous", 0.15, "Regime-dependent: risk-on liquidity vs. inflation-hedge narrative; "
                                                "no stable sign historically")],
    "NG": [("UNG", "instrument", "same", 0.9, "Front-month NG ETF"),
           ("power", "commodity", "same", 0.5, "Gas sets marginal power price in most US ISOs"),
           ("LNG", "equity", "ambiguous", 0.3, "Cheniere earnings driven by spread to global gas, not HH alone")],
    "RB": [("refiners", "sector", "same", 0.5, "Product cracks widen when products rise vs crude")],
    "HG": [("FCX", "equity", "same", 0.6, "Copper miner beta")],
}


def _flip(d: str) -> str:
    return {"up": "down", "down": "up"}.get(d, d)


def map_event(e: Event) -> tuple[list[tuple[GeoAsset, float]], list[Exposure]]:
    assets = exposed_assets(e)
    exposures: dict[tuple[str, int], Exposure] = {}

    def add(x: Exposure):
        k = (x.target, x.order)
        if k not in exposures or exposures[k].magnitude < x.magnitude:
            exposures[k] = x

    if e.category in (C.inventory_report, C.satellite_observation):
        change = float(e.raw.get("change", e.raw.get("est_volume_change_bbl", 0)) or 0)
        z = float(e.raw.get("z", 0) or 0)
        direction = "up" if change < 0 else "down"  # draw → bullish price
        for comm in e.commodities:
            for tgt, ttype, w in INVENTORY_TARGETS.get(comm, []):
                add(Exposure(target=tgt, target_type=ttype, order=1, direction=direction,
                             magnitude=round(min(1.0, w * max(e.severity, abs(z) / 3)), 3),
                             path=[e.title, f"{COMMODITIES.get(comm, {}).get('name', comm)} "
                                            f"{'draw' if change < 0 else 'build'}", tgt],
                             rationale=f"Inventory {'draw' if change < 0 else 'build'} vs norm (z={z:+.2f}) implies "
                                       f"{'tighter' if change < 0 else 'looser'} balance."))
    else:
        for asset, dist in assets:
            prox = 1.0 if dist < 0 else max(0.2, 1 - dist / max(impact_radius_km(e), 1))
            for rule in RULES:
                if asset.type in rule.asset_types and e.category in rule.categories:
                    for tgt, ttype, direction, w in rule.effects:
                        hw = hazard_weight(e, asset.type)
                        add(Exposure(target=tgt, target_type=ttype, order=1, direction=direction,
                                     magnitude=round(min(1.0, w * e.severity * prox * hw), 3),
                                     path=[e.title, asset.name, rule.implication, tgt],
                                     rationale=f"{asset.name} ({asset.capacity or asset.type.value}) is "
                                               f"{'in the affected area' if dist < 0 else f'{dist:.0f} km from the event'}; "
                                               f"hazard→asset weight {hw:.2f}. Proximity risk, not a confirmed outage."))
    for (tgt, order), x in list(exposures.items()):
        if order != 1:
            continue
        for tgt2, ttype2, rel, w, why in SECOND_ORDER.get(tgt, []):
            d = x.direction if rel == "same" else ("ambiguous" if rel == "ambiguous" else _flip(x.direction))
            if x.direction == "ambiguous":
                d = "ambiguous"
            add(Exposure(target=tgt2, target_type=ttype2, order=2, direction=d,
                         magnitude=round(x.magnitude * w, 3), path=x.path + [tgt2], rationale=why))
    return assets, sorted(exposures.values(), key=lambda x: (x.order, -x.magnitude))
