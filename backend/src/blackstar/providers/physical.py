"""Physical-world providers: USGS earthquakes, NOAA/NWS alerts, NASA FIRMS fires, EIA inventories."""

from __future__ import annotations

import csv
import io
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from ..geo.registry import STATE_TO_REGION
from ..schemas import Event, EventCategory, GeoPoint, SourceRef, stable_id
from .base import Provider

_STATE_RE = re.compile(r",\s*([A-Z]{2})$")
_US_STATE_NAMES = {
    "Alaska": "AK", "California": "CA", "Hawaii": "HI", "Nevada": "NV", "Oklahoma": "OK", "Texas": "TX",
    "Washington": "WA", "Oregon": "OR", "Idaho": "ID", "Montana": "MT", "Utah": "UT", "Wyoming": "WY",
    "New Mexico": "NM", "Arizona": "AZ", "Colorado": "CO", "Kansas": "KS", "Arkansas": "AR",
    "Tennessee": "TN", "Missouri": "MO", "Kentucky": "KY", "Puerto Rico": "PR", "Illinois": "IL",
}


def _regions(states: list[str]) -> list[str]:
    return sorted({STATE_TO_REGION[s] for s in states if s in STATE_TO_REGION})


# ---------------------------------------------------------------------------
@dataclass
class USGSProvider(Provider):
    id: str = "usgs"
    name: str = "USGS Earthquake Hazards Program"
    category: str = "physical"
    docs_url: str | None = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php"
    quality: float = 0.97
    default_ttl: float = 120

    async def events(self, feed: str = "2.5_day") -> list[Event]:
        url = f"https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/{feed}.geojson"
        data, fetched, stale = await self.cached(feed, lambda: self.request("GET", url))
        out: list[Event] = []
        for f in data.get("features", []):
            p, g = f["properties"], f["geometry"]["coordinates"]
            place = p.get("place") or ""
            st = None
            m = _STATE_RE.search(place)
            if m:
                st = m.group(1)
            else:
                for name, code in _US_STATE_NAMES.items():
                    if place.endswith(name):
                        st = code
            if not st:
                continue  # non-US event
            mag = float(p.get("mag") or 0)
            out.append(Event(
                id=f"usgs:{f['id']}",
                category=EventCategory.earthquake,
                title=f"M{mag:.1f} earthquake — {place}",
                summary=f"Depth {g[2]:.0f} km. PAGER alert: {p.get('alert') or 'none'}. Tsunami flag: {p.get('tsunami')}.",
                occurred_at=datetime.fromtimestamp(p["time"] / 1000, tz=timezone.utc),
                location=GeoPoint(lat=g[1], lon=g[0]),
                area_desc=place, states=[st], regions=_regions([st]),
                severity=min(1.0, max(0.0, (mag - 2.5) / 4.5)),
                source=SourceRef(provider=self.id, name=self.name, url=p.get("url"),
                                 observed_at=datetime.fromtimestamp(p["time"] / 1000, tz=timezone.utc),
                                 fetched_at=fetched, mode="cached" if stale else "live", quality=self.quality),
                raw={"mag": mag, "depth_km": g[2], "alert": p.get("alert"), "felt": p.get("felt")},
            ))
        return out


# ---------------------------------------------------------------------------
_NWS_CATEGORY = [
    (("Hurricane", "Tropical Storm", "Storm Surge"), EventCategory.hurricane),
    (("Flood", "Flash Flood", "Coastal Flood"), EventCategory.flood),
    (("Winter", "Blizzard", "Ice Storm", "Freeze", "Wind Chill", "Cold", "Snow"), EventCategory.winter_storm),
    (("Heat",), EventCategory.heat),
    (("Fire", "Red Flag"), EventCategory.wildfire),
]
_NWS_SEV = {"Extreme": 1.0, "Severe": 0.75, "Moderate": 0.45, "Minor": 0.2, "Unknown": 0.2}


@dataclass
class NWSProvider(Provider):
    id: str = "nws"
    name: str = "NOAA National Weather Service alerts"
    category: str = "physical"
    docs_url: str | None = "https://www.weather.gov/documentation/services-web-api"
    quality: float = 0.97
    default_ttl: float = 180

    async def events(self, min_severity: str = "Severe") -> list[Event]:
        sev = "Extreme,Severe" if min_severity == "Severe" else "Extreme,Severe,Moderate"
        url = "https://api.weather.gov/alerts/active"
        params = {"status": "actual", "message_type": "alert,update", "severity": sev}
        data, fetched, stale = await self.cached(
            sev, lambda: self.request("GET", url, params=params, headers={"Accept": "application/geo+json"}))
        out: list[Event] = []
        for f in data.get("features", []):
            p = f["properties"]
            ugc = p.get("geocode", {}).get("UGC", []) or []
            states = sorted({u[:2] for u in ugc if len(u) >= 2})
            cat = EventCategory.severe_weather
            for keys, c in _NWS_CATEGORY:
                if any(k in (p.get("event") or "") for k in keys):
                    cat = c
                    break
            loc = None
            geom = f.get("geometry")
            if geom and geom.get("type") == "Polygon":
                pts = geom["coordinates"][0]
                loc = GeoPoint(lat=sum(p_[1] for p_ in pts) / len(pts), lon=sum(p_[0] for p_ in pts) / len(pts))
            ts = p.get("onset") or p.get("sent")
            out.append(Event(
                id=f"nws:{stable_id(p.get('id'))}",
                category=cat,
                title=p.get("headline") or p.get("event") or "NWS alert",
                summary=f"{p.get('event')} · severity {p.get('severity')} · certainty {p.get('certainty')} · urgency {p.get('urgency')}",
                occurred_at=datetime.fromisoformat(ts) if ts else fetched,
                location=loc, area_desc=(p.get("areaDesc") or "")[:300], states=states, regions=_regions(states),
                severity=_NWS_SEV.get(p.get("severity"), 0.2),
                source=SourceRef(provider=self.id, name=self.name, url=p.get("@id") or p.get("id"),
                                 observed_at=datetime.fromisoformat(p["sent"]) if p.get("sent") else None,
                                 fetched_at=fetched, mode="cached" if stale else "live", quality=self.quality),
                raw={"event": p.get("event"), "expires": p.get("expires"), "sender": p.get("senderName")},
            ))
        return out


# ---------------------------------------------------------------------------
@dataclass
class FIRMSProvider(Provider):
    id: str = "firms"
    name: str = "NASA FIRMS active fires (VIIRS)"
    category: str = "physical"
    requires: list[str] = None  # type: ignore[assignment]
    docs_url: str | None = "https://firms.modaps.eosdis.nasa.gov/api/area/"
    quality: float = 0.9
    default_ttl: float = 900

    def __post_init__(self):
        self.requires = ["FIRMS_MAP_KEY"]
        super().__post_init__()

    async def events(self, bbox=(-125.0, 24.0, -66.0, 50.0), days: int = 1) -> list[Event]:
        self.ensure_ready()
        key = self.settings.firms_map_key
        area = ",".join(str(x) for x in bbox)
        url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/VIIRS_SNPP_NRT/{area}/{days}"
        text, fetched, stale = await self.cached(area + str(days), lambda: self.request("GET", url, expect="text"))
        cells: dict[tuple[int, int], list[dict]] = defaultdict(list)
        for row in csv.DictReader(io.StringIO(text)):
            try:
                lat, lon = float(row["latitude"]), float(row["longitude"])
            except (KeyError, ValueError):
                continue
            if row.get("confidence") == "l":
                continue
            cells[(int(lat * 4), int(lon * 4))].append(row)  # 0.25° clusters
        out: list[Event] = []
        for (cy, cx), rows in cells.items():
            frp = sum(float(r.get("frp") or 0) for r in rows)
            if len(rows) < 5 and frp < 100:
                continue  # ignore isolated hotspots (flares, ag burns)
            lat = statistics.fmean(float(r["latitude"]) for r in rows)
            lon = statistics.fmean(float(r["longitude"]) for r in rows)
            latest = max(rows, key=lambda r: (r["acq_date"], r["acq_time"]))
            t = datetime.strptime(latest["acq_date"] + latest["acq_time"].zfill(4), "%Y-%m-%d%H%M").replace(tzinfo=timezone.utc)
            out.append(Event(
                id=f"firms:{cy}:{cx}:{latest['acq_date']}",
                category=EventCategory.wildfire,
                title=f"Active fire cluster: {len(rows)} detections, FRP {frp:.0f} MW near {lat:.2f},{lon:.2f}",
                summary="VIIRS S-NPP near-real-time thermal anomalies (nominal/high confidence), clustered at 0.25°.",
                occurred_at=t, location=GeoPoint(lat=lat, lon=lon),
                severity=min(1.0, frp / 2000), states=[], regions=[],
                source=SourceRef(provider=self.id, name=self.name, url=self.docs_url, observed_at=t,
                                 fetched_at=fetched, mode="cached" if stale else "live", quality=self.quality),
                raw={"detections": len(rows), "frp_mw": round(frp, 1)},
            ))
        return out


# ---------------------------------------------------------------------------
EIA_SERIES = {
    "us_crude_stocks": ("PET.WCESTUS1.W", "US commercial crude oil stocks (ex-SPR)", "kbbl", ["crude_wti"], []),
    "cushing_stocks": ("PET.W_EPC0_SAX_YCUOK_MBBL.W", "Cushing, OK crude oil stocks", "kbbl", ["crude_wti"], ["OK"]),
    "gulf_crude_stocks": ("PET.WCESTP31.W", "Gulf Coast (PADD 3) crude oil stocks", "kbbl", ["crude_wti"], ["TX", "LA"]),
    "us_gasoline_stocks": ("PET.WGTSTUS1.W", "US total motor gasoline stocks", "kbbl", ["gasoline"], []),
    "us_distillate_stocks": ("PET.WDISTUS1.W", "US distillate fuel oil stocks", "kbbl", ["diesel"], []),
    "refinery_utilization": ("PET.WPULEUS3.W", "US refinery utilization", "%", ["crude_wti", "gasoline"], []),
    "natgas_storage": ("NG.NW2_EPG0_SWO_R48_BCF.W", "Lower-48 working gas in storage", "bcf", ["natgas"], []),
    "wti_spot": ("PET.RWTC.D", "WTI Cushing spot price", "$/bbl", ["crude_wti"], []),
    "brent_spot": ("PET.RBRTE.D", "Brent spot price", "$/bbl", ["crude_wti"], []),
    "henry_hub_spot": ("NG.RNGWHHD.D", "Henry Hub natural gas spot price", "$/MMBtu", ["natgas"], []),
}


@dataclass
class EIAProvider(Provider):
    id: str = "eia"
    name: str = "US Energy Information Administration (API v2)"
    category: str = "physical"
    requires: list[str] = None  # type: ignore[assignment]
    docs_url: str | None = "https://www.eia.gov/opendata/documentation.php"
    quality: float = 0.98
    default_ttl: float = 1800

    def __post_init__(self):
        self.requires = ["EIA_API_KEY"]
        super().__post_init__()

    async def series(self, key: str, length: int = 30) -> tuple[list[tuple[str, float]], SourceRef]:
        """Returns [(period, value)] newest-first and its SourceRef."""
        self.ensure_ready()
        sid, label, unit, _, _ = EIA_SERIES[key]
        url = f"https://api.eia.gov/v2/seriesid/{sid}"
        params = {"api_key": self.settings.eia_api_key, "length": length}
        # EIA's CDN rejects custom User-Agent strings; send the HTTP library's own default UA instead.
        import httpx
        hdr = {"User-Agent": f"python-httpx/{httpx.__version__}"}
        data, fetched, stale = await self.cached(f"{sid}:{length}",
                                                 lambda: self.request("GET", url, params=params, headers=hdr))
        rows = data.get("response", {}).get("data", [])
        pts = [(r["period"], float(r["value"])) for r in rows if r.get("value") not in (None, "")]
        pts.sort(key=lambda x: x[0], reverse=True)
        src = SourceRef(provider=self.id, name=f"EIA · {label}", url=f"https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?n=PET&s={sid.split('.')[1]}&f=W" if sid.startswith("PET") else "https://www.eia.gov/naturalgas/storage/",
                        observed_at=datetime.fromisoformat(pts[0][0]).replace(tzinfo=timezone.utc) if pts else None,
                        fetched_at=fetched, mode="cached" if stale else "delayed", quality=self.quality,
                        license_note="US government public domain data")
        return pts, src

    async def inventory_events(self) -> list[Event]:
        """Weekly change vs the SEASONAL norm: the same calendar week's change in each of the prior 5 years.

        (Trailing-window comparisons are wrong for storage: winter draws / summer builds are normal.)
        """
        out: list[Event] = []
        for key in ("us_crude_stocks", "cushing_stocks", "gulf_crude_stocks", "us_gasoline_stocks",
                    "us_distillate_stocks", "natgas_storage"):
            sid, label, unit, comms, states = EIA_SERIES[key]
            pts, src = await self.series(key, length=320)
            if len(pts) < 60:
                continue
            dated = [(datetime.fromisoformat(p).date(), v) for p, v in pts]  # newest first
            changes = [(dated[i][0], dated[i][1] - dated[i + 1][1]) for i in range(len(dated) - 1)]
            d0, latest = changes[0]
            seasonal = []
            for yrs in range(1, 6):
                target = d0.replace(year=d0.year - yrs)
                near = min(changes[1:], key=lambda c: abs((c[0] - target).days))
                if abs((near[0] - target).days) <= 4:
                    seasonal.append((near[0].isoformat(), near[1]))
            if len(seasonal) < 3:
                continue
            vals = [v for _, v in seasonal]
            mu = statistics.fmean(vals)
            trailing_sd = statistics.pstdev([c for _, c in changes[1:27]]) or 1.0
            sd = max(statistics.stdev(vals), 0.25 * trailing_sd)  # small-sample floor
            z = (latest - mu) / sd
            direction = "build" if latest > 0 else "draw"
            surprise = "bigger draw / smaller build than seasonal" if z < 0 else "smaller draw / bigger build than seasonal"
            level = dated[0][1]
            out.append(Event(
                id=f"eia:{key}:{d0.isoformat()}",
                category=EventCategory.inventory_report,
                title=f"{label}: {direction} of {abs(latest):,.0f} {unit} (wk ending {d0}) vs 5-yr same-week avg {mu:+,.0f}",
                summary=(f"Level {level:,.0f} {unit}. Change {latest:+,.0f} vs 5-year same-week mean {mu:+,.0f} "
                         f"(σ {sd:,.0f}, n={len(vals)}); z = {z:+.2f} — {surprise}."),
                occurred_at=src.observed_at or src.fetched_at, states=states,
                regions=_regions(states), severity=min(1.0, abs(z) / 3), commodities=comms, source=src,
                raw={"series": sid, "level": level, "change": latest - mu, "reported_change": latest, "z": round(z, 3),
                     "seasonal_mean_change": mu, "sd": sd, "unit": unit, "seasonal_samples": seasonal,
                     "history": pts[:12]},
            ))
        return out
