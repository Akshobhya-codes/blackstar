"""USDA NAIP aerial orthoimagery (0.3–1.0 m) via Microsoft Planetary Computer.

* STAC search: https://planetarycomputer.microsoft.com/api/stac/v1/search  (keyless)
* Rendering:   https://planetarycomputer.microsoft.com/api/data/v1/item/bbox/{bbox}.png  (keyless,
  max 2048 px per side — larger areas are tiled here)

NAIP is public domain (USDA FPAC). Each state is flown roughly every 2–3 years,
so NAIP gives sparse-but-sharp snapshots: per-tank floating-roof measurements and
exact tank geometry for the denser Sentinel-2 tier.
"""

from __future__ import annotations

import asyncio
import io
import math
from dataclasses import dataclass
from datetime import datetime

import numpy as np
from PIL import Image

from ..schemas import SourceRef, stable_id
from .base import Provider

STAC_SEARCH = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
RENDER = "https://planetarycomputer.microsoft.com/api/data/v1/item/bbox/{minx},{miny},{maxx},{maxy}.png"
MAX_PX = 2048


@dataclass
class NaipItem:
    id: str
    acquired: datetime
    year: str
    gsd_m: float
    bbox: tuple[float, float, float, float]
    state: str | None
    placeholder_time: bool


def bbox_size_m(bbox: tuple[float, float, float, float]) -> tuple[float, float]:
    minx, miny, maxx, maxy = bbox
    lat = (miny + maxy) / 2
    return (maxx - minx) * 111_320 * math.cos(math.radians(lat)), (maxy - miny) * 110_540


def intersects(a, b) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


@dataclass
class NAIPProvider(Provider):
    id: str = "naip"
    name: str = "USDA NAIP aerial imagery via Microsoft Planetary Computer"
    category: str = "satellite"
    docs_url: str | None = "https://planetarycomputer.microsoft.com/dataset/naip"
    quality: float = 0.92
    default_ttl: float = 86400
    min_interval: float = 0.1

    def __post_init__(self):
        super().__post_init__()
        self._sem = asyncio.Semaphore(4)

    def source(self, item: NaipItem | None = None) -> SourceRef:
        return SourceRef(provider=self.id, name=f"USDA NAIP {item.year} ({item.gsd_m:g} m)" if item else self.name,
                         url="https://planetarycomputer.microsoft.com/dataset/naip",
                         observed_at=item.acquired if item else None, mode="delayed", quality=self.quality,
                         license_note="USDA FPAC public domain")

    async def search(self, bbox: tuple[float, float, float, float], limit: int = 100) -> list[NaipItem]:
        body = {"collections": ["naip"], "bbox": list(bbox), "limit": limit,
                "sortby": [{"field": "datetime", "direction": "desc"}]}
        data, _, _ = await self.cached(f"search:{bbox}", lambda: self.request(
            "POST", STAC_SEARCH, json=body, headers={"Content-Type": "application/json"}))
        items = []
        for f in data.get("features", []):
            p = f["properties"]
            dt = datetime.fromisoformat(p["datetime"].replace("Z", "+00:00"))
            items.append(NaipItem(id=f["id"], acquired=dt, year=str(p.get("naip:year", dt.year)),
                                  gsd_m=float(p.get("gsd", 1.0)), bbox=tuple(f["bbox"]), state=p.get("naip:state"),
                                  placeholder_time=(dt.minute == 0 and dt.second == 0 and dt.hour in (0, 16))))
        return items

    @staticmethod
    def by_year(items: list[NaipItem]) -> dict[str, list[NaipItem]]:
        out: dict[str, list[NaipItem]] = {}
        for it in items:
            out.setdefault(it.year, []).append(it)
        return dict(sorted(out.items(), reverse=True))

    async def render(self, item_id: str, bbox: tuple[float, float, float, float], width: int, height: int) -> bytes:
        width, height = min(MAX_PX, width), min(MAX_PX, height)
        key = stable_id("naip", item_id, [round(x, 6) for x in bbox], width, height)
        path = self.settings.data_dir / "imagery" / f"naip_{key}.png"
        if path.exists():
            return path.read_bytes()
        url = RENDER.format(minx=bbox[0], miny=bbox[1], maxx=bbox[2], maxy=bbox[3])
        params = {"collection": "naip", "item": item_id, "assets": "image", "asset_bidx": "image|1,2,3",
                  "width": width, "height": height}
        async with self._sem:
            png = await self.request("GET", url, params=params, expect="bytes", timeout=90)
        if not png.startswith(b"\x89PNG"):
            raise ValueError("NAIP render did not return PNG")
        path.write_bytes(png)
        return png

    async def mosaic(self, items: list[NaipItem], bbox: tuple[float, float, float, float],
                     gsd_m: float) -> tuple[np.ndarray, float]:
        """RGBA float32 mosaic of all `items` over bbox at ≈gsd_m (single request per item; ≤2048 px)."""
        wm, hm = bbox_size_m(bbox)
        w, h = int(round(wm / gsd_m)), int(round(hm / gsd_m))
        if max(w, h) > MAX_PX:
            f = MAX_PX / max(w, h)
            w, h = int(w * f), int(h * f)
        eff_gsd = wm / w
        canvas = np.zeros((h, w, 4), dtype=np.float32)
        hits = [it for it in items if intersects(it.bbox, bbox)]
        pngs = await asyncio.gather(*(self.render(it.id, bbox, w, h) for it in hits), return_exceptions=True)
        for png in pngs:
            if isinstance(png, BaseException):
                continue
            arr = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA")).astype(np.float32) / 255.0
            if arr.shape[:2] != (h, w):
                continue
            fill = (canvas[..., 3] < 0.5) & (arr[..., 3] > 0.5)
            canvas[fill] = arr[fill]
        return canvas, eff_gsd

    @staticmethod
    def tiles(bbox: tuple[float, float, float, float], gsd_m: float, overlap_m: float = 160.0):
        """Split bbox into ≤2048 px tiles at gsd_m with overlap (so every tank lies wholly in one tile)."""
        minx, miny, maxx, maxy = bbox
        lat = (miny + maxy) / 2
        mx = 111_320 * math.cos(math.radians(lat))
        my = 110_540
        tile_m = MAX_PX * gsd_m
        step_m = tile_m - overlap_m
        out = []
        y = miny
        while y < maxy:
            x = minx
            y1 = min(maxy, y + tile_m / my)
            while x < maxx:
                x1 = min(maxx, x + tile_m / mx)
                out.append((round(x, 6), round(y, 6), round(x1, 6), round(y1, 6)))
                if x1 >= maxx:
                    break
                x += step_m / mx
            if y1 >= maxy:
                break
            y += step_m / my
        return out


def save_png(arr: np.ndarray, path) -> None:
    Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8), "RGBA").save(path, optimize=True)
