"""Umbra SAR Open Data (CC BY 4.0) — coverage discovery over a static STAC tree on AWS.

The catalog is year → month → day → item with no search API, so we crawl it
once, cache a compact {id, datetime, bbox, resolution, href} index on disk, and
answer "does Umbra have sub-metre SAR over this asset?" from the index.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from urllib.parse import urljoin

from .base import Provider

ROOT = "https://umbra-open-data-catalog.s3.us-west-2.amazonaws.com/stac/catalog.json"


@dataclass
class UmbraProvider(Provider):
    id: str = "umbra"
    name: str = "Umbra SAR Open Data (AWS, CC BY 4.0)"
    category: str = "satellite"
    docs_url: str | None = "https://registry.opendata.aws/umbra-open-data/"
    quality: float = 0.9
    default_ttl: float = 86400
    index_max_age_s: float = 7 * 86400

    def __post_init__(self):
        super().__post_init__()
        self._index: list[dict] | None = None
        self._building: asyncio.Task | None = None

    @property
    def index_path(self):
        return self.settings.data_dir / "cache" / "umbra_index.json"

    def index_state(self) -> dict:
        p = self.index_path
        if self._index is not None:
            return {"state": "ready", "items": len(self._index)}
        if p.exists():
            return {"state": "on_disk", "age_s": time.time() - p.stat().st_mtime}
        if self._building and not self._building.done():
            return {"state": "building"}
        return {"state": "missing"}

    def _load(self) -> list[dict] | None:
        if self._index is None and self.index_path.exists() and \
                time.time() - self.index_path.stat().st_mtime < self.index_max_age_s:
            self._index = json.loads(self.index_path.read_text())
        return self._index

    async def _get(self, url: str) -> dict:
        return await self.request("GET", url, timeout=30, retries=2)

    async def build_index(self, concurrency: int = 24) -> list[dict]:
        sem = asyncio.Semaphore(concurrency)
        items: list[dict] = []

        async def walk(url: str):
            async with sem:
                try:
                    d = await self._get(url)
                except Exception:  # noqa: BLE001 — a broken branch must not abort the crawl
                    return
            if d.get("type") == "Feature":
                p = d.get("properties", {})
                items.append({"id": d.get("id"), "datetime": p.get("datetime"), "bbox": d.get("bbox"),
                              "res_range_m": p.get("umbra:best_resolution_range_meters"),
                              "res_az_m": p.get("umbra:best_resolution_azimuth_meters"),
                              "mode": p.get("sar:instrument_mode"), "href": url})
                return
            kids = [urljoin(url, lk["href"]) for lk in d.get("links", []) if lk.get("rel") in ("child", "item")]
            await asyncio.gather(*(walk(k) for k in kids))

        await walk(ROOT)
        self.index_path.write_text(json.dumps(items))
        self._index = items
        return items

    def ensure_index_background(self) -> None:
        if self._load() is None and (self._building is None or self._building.done()):
            self._building = asyncio.create_task(self.build_index())

    async def coverage(self, bbox: tuple[float, float, float, float], wait: bool = False) -> dict:
        idx = self._load()
        if idx is None:
            if wait:
                idx = await self.build_index()
            else:
                self.ensure_index_background()
                return {"status": "indexing", "items": [],
                        "detail": "Crawling Umbra open-data STAC index in the background (first run only)."}
        hits = [it for it in idx if it.get("bbox") and not (
            it["bbox"][2] <= bbox[0] or it["bbox"][0] >= bbox[2] or it["bbox"][3] <= bbox[1] or it["bbox"][1] >= bbox[3])]
        hits.sort(key=lambda x: x.get("datetime") or "", reverse=True)
        return {"status": "covered" if hits else "no_coverage", "items": hits[:50], "indexed_items": len(idx),
                "detail": (f"{len(hits)} Umbra SAR collects intersect this asset." if hits else
                           f"None of {len(idx)} Umbra open-data collects intersect this asset.")}
