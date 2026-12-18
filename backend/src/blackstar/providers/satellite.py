"""Copernicus Data Space Ecosystem (Sentinel Hub APIs): catalog search + true-colour rendering.

Secrets stay server-side; rendered imagery is cached under data/imagery and
served to the UI through Blackstar's own endpoint.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from ..schemas import ImageryScene, SourceRef, stable_id, utcnow
from .base import Provider, ProviderUnavailable

TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
CATALOG_URL = "https://sh.dataspace.copernicus.eu/catalog/v1/search"
PROCESS_URL = "https://sh.dataspace.copernicus.eu/process/v1"

TRUE_COLOR = """//VERSION=3
function setup(){return {input:["B02","B03","B04","dataMask"],output:{bands:4}};}
function evaluatePixel(s){return [2.5*s.B04,2.5*s.B03,2.5*s.B02,s.dataMask];}
"""


REFLECTANCE = """//VERSION=3
function setup(){return {input:["B02","B03","B04","B08","SCL","dataMask"],
  output:{bands:1, sampleType:"UINT16"}};}
function evaluatePixel(s){
  // SCL: 0 no-data, 1 saturated, 3 cloud shadow, 8/9 cloud, 10 cirrus, 11 snow
  if (s.dataMask==0 || [0,1,3,8,9,10,11].indexOf(s.SCL) >= 0) return [0];
  return [Math.max(1, Math.min(65535, 10000*(s.B02+s.B03+s.B04+s.B08)/4))];
}
"""


def solar_position(ts: datetime, lat: float, lon: float) -> tuple[float, float]:
    """Sun (elevation°, azimuth° clockwise from north) — NOAA low-precision algorithm (±0.5°)."""
    ts = ts.astimezone(timezone.utc)
    doy = ts.timetuple().tm_yday
    hour = ts.hour + ts.minute / 60 + ts.second / 3600
    g = 2 * math.pi / 365 * (doy - 1 + (hour - 12) / 24)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    tst = hour * 60 + eqt + 4 * lon
    ha = math.radians(tst / 4 - 180)
    phi = math.radians(lat)
    cos_z = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(ha)
    zen = math.acos(max(-1, min(1, cos_z)))
    az = math.degrees(math.atan2(math.sin(ha), math.cos(ha) * math.sin(phi) - math.tan(decl) * math.cos(phi))) + 180
    return 90 - math.degrees(zen), az % 360


@dataclass
class CopernicusProvider(Provider):
    id: str = "copernicus"
    name: str = "Copernicus Data Space · Sentinel-2 L2A"
    category: str = "satellite"
    requires: list[str] = None  # type: ignore[assignment]
    docs_url: str | None = "https://documentation.dataspace.copernicus.eu/APIs/SentinelHub.html"
    quality: float = 0.9
    default_ttl: float = 3600

    def __post_init__(self):
        self.requires = ["COPERNICUS_CLIENT_ID", "COPERNICUS_CLIENT_SECRET"]
        super().__post_init__()
        self._token: str | None = None
        self._token_exp = 0.0

    async def _auth(self) -> dict[str, str]:
        self.ensure_ready()
        if not self._token or time.time() > self._token_exp - 60:
            d = await self.request("POST", TOKEN_URL, data={
                "grant_type": "client_credentials", "client_id": self.settings.copernicus_client_id,
                "client_secret": self.settings.copernicus_client_secret})
            self._token = d["access_token"]
            self._token_exp = time.time() + float(d.get("expires_in", 600))
        return {"Authorization": f"Bearer {self._token}"}

    async def search(self, bbox: tuple[float, float, float, float], days: int = 60,
                     max_cloud: float = 40, limit: int = 20) -> list[ImageryScene]:
        hdr = await self._auth()
        end = utcnow()
        start = end - timedelta(days=days)
        body = {"bbox": list(bbox), "datetime": f"{start:%Y-%m-%dT%H:%M:%SZ}/{end:%Y-%m-%dT%H:%M:%SZ}",
                "collections": ["sentinel-2-l2a"], "limit": limit,
                "filter": f"eo:cloud_cover < {max_cloud}", "filter-lang": "cql2-text",
                "fields": {"include": ["id", "properties.datetime", "properties.eo:cloud_cover"]}}
        data, fetched, stale = await self.cached(f"s:{bbox}:{days}:{max_cloud}", lambda: self.request(
            "POST", CATALOG_URL, json=body, headers=hdr | {"Content-Type": "application/json"}))
        lat = (bbox[1] + bbox[3]) / 2
        lon = (bbox[0] + bbox[2]) / 2
        scenes = []
        for f in data.get("features", []):
            ts = datetime.fromisoformat(f["properties"]["datetime"].replace("Z", "+00:00"))
            el, az = solar_position(ts, lat, lon)
            scenes.append(ImageryScene(
                id=f["id"], collection="sentinel-2-l2a", acquired_at=ts, bbox=bbox,
                cloud_cover=f["properties"].get("eo:cloud_cover"), gsd_m=10.0,
                sun_elevation_deg=round(el, 2), sun_azimuth_deg=round(az, 2),
                source=SourceRef(provider=self.id, name=self.name, url="https://browser.dataspace.copernicus.eu/",
                                 observed_at=ts, fetched_at=fetched, mode="cached" if stale else "live",
                                 quality=self.quality, license_note="Copernicus Sentinel data, free & open"),
            ))
        scenes.sort(key=lambda s: s.acquired_at, reverse=True)
        return scenes

    async def render(self, scene: ImageryScene, max_px: int = 1024) -> bytes:
        """True-colour PNG for the scene's acquisition day, cached on disk."""
        path = self.settings.data_dir / "imagery" / f"{stable_id(scene.id, scene.bbox)}.png"
        if path.exists():
            return path.read_bytes()
        hdr = await self._auth()
        minx, miny, maxx, maxy = scene.bbox
        w_m = (maxx - minx) * 111_320 * math.cos(math.radians((miny + maxy) / 2))
        h_m = (maxy - miny) * 110_540
        w = min(max_px, max(64, int(w_m / scene.gsd_m)))
        h = min(max_px, max(64, int(h_m / scene.gsd_m)))
        day = scene.acquired_at
        body = {
            "input": {"bounds": {"bbox": list(scene.bbox),
                                 "properties": {"crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"}},
                      "data": [{"type": "sentinel-2-l2a", "dataFilter": {
                          "timeRange": {"from": f"{day - timedelta(minutes=30):%Y-%m-%dT%H:%M:%SZ}",
                                        "to": f"{day + timedelta(minutes=30):%Y-%m-%dT%H:%M:%SZ}"}}}]},
            "output": {"width": w, "height": h, "responses": [{"identifier": "default", "format": {"type": "image/png"}}]},
            "evalscript": TRUE_COLOR,
        }
        png = await self.request("POST", PROCESS_URL, json=body, expect="bytes", timeout=60,
                                 headers=hdr | {"Content-Type": "application/json", "Accept": "image/png"})
        if not png.startswith(b"\x89PNG"):
            raise ProviderUnavailable(self.id, "degraded", "process API did not return PNG")
        path.write_bytes(png)
        return png

    async def render_reflectance(self, scene: ImageryScene, out_gsd_m: float = 2.5, max_px: int = 2048) -> bytes:
        """Single-band 16-bit PNG: mean of B02,B03,B04,B08 (all native 10 m) surface reflectance ×10000,
        nearest-neighbour oversampled to `out_gsd_m` so disk-area averages equal area-weighted pixel
        means. Pixels the L2A Scene Classification flags as cloud/shadow/cirrus/snow/no-data are 0."""
        path = self.settings.data_dir / "imagery" / f"s2refl_{stable_id(scene.id, scene.bbox, out_gsd_m)}.png"
        if path.exists():
            return path.read_bytes()
        hdr = await self._auth()
        minx, miny, maxx, maxy = scene.bbox
        w_m = (maxx - minx) * 111_320 * math.cos(math.radians((miny + maxy) / 2))
        h_m = (maxy - miny) * 110_540
        w = min(max_px, max(16, int(w_m / out_gsd_m)))
        h = min(max_px, max(16, int(h_m / out_gsd_m)))
        day = scene.acquired_at
        body = {
            "input": {"bounds": {"bbox": list(scene.bbox),
                                 "properties": {"crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"}},
                      "data": [{"type": "sentinel-2-l2a", "dataFilter": {
                          "timeRange": {"from": f"{day - timedelta(minutes=30):%Y-%m-%dT%H:%M:%SZ}",
                                        "to": f"{day + timedelta(minutes=30):%Y-%m-%dT%H:%M:%SZ}"}},
                                "processing": {"upsampling": "NEAREST"}}]},
            "output": {"width": w, "height": h,
                       "responses": [{"identifier": "default", "format": {"type": "image/png"}}]},
            "evalscript": REFLECTANCE,
        }
        png = await self.request("POST", PROCESS_URL, json=body, expect="bytes", timeout=90,
                                 headers=hdr | {"Content-Type": "application/json", "Accept": "image/png"})
        if not png.startswith(b"\x89PNG"):
            raise ProviderUnavailable(self.id, "degraded", "process API did not return PNG")
        path.write_bytes(png)
        return png

    @staticmethod
    def image_path_id(scene: ImageryScene) -> str:
        return stable_id(scene.id, scene.bbox)
