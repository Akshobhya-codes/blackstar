"""Orbital Resolution Ladder — Blackstar's satellite/aerial inventory intelligence.

Tier 1  NAIP aerial (0.3–1.0 m, public domain, ~2–3 yr revisit)   → per-tank floating-roof measurement
Tier 2  Sentinel-2 L2A (10 m, ~5 day revisit, needs Copernicus)   → EXPERIMENTAL sub-pixel unmixing using
                                                                     NAIP-derived tank geometry
Tier 3  Umbra SAR open data (sub-metre, cloud-independent)        → coverage discovery
Tier 4  Commercial VHR / analyst upload (≤2 m)                     → per-tank measurement on demand

Every observation carries its method, caveats and an empirically grounded confidence
(see calibration.py). Nothing is invented: if a tier cannot run, it says why.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import re
import typing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from PIL import Image

from ..analysis.orbital import (DEFAULT_TANK_HEIGHT_M, apply_stretch, stretch_params, MAX_GSD_FOR_SHADOW_M, analyze_array, circular_median_deg,
                                dedupe_circles, detect_tanks, empirical_sun_azimuth, gray_from_rgba, load_gray, tank_capacity_bbl)
from ..config import get_settings
from ..geo.registry import ASSETS
from ..providers.base import ProviderUnavailable
from ..providers.naip import NAIPProvider, NaipItem, bbox_size_m, save_png
from ..providers.physical import EIAProvider
from ..providers.satellite import CopernicusProvider, solar_position
from ..providers.umbra import UmbraProvider
from ..schemas import (ImageryScene, ProviderState, SatelliteObservation, SourceRef, TankMeasurement, stable_id,
                       utcnow)
from .calibration import calibrate, calibration_term
from .unmixing import GeoTank, unmix_scene

log = logging.getLogger("blackstar.orbital")
ALGO_VERSION = "naip-v6"

NAIP = NAIPProvider()
COPERNICUS = CopernicusProvider()
UMBRA = UmbraProvider()
_EIA = EIAProvider()
ORBITAL_PROVIDERS = [NAIP, COPERNICUS, UMBRA]

_locks: dict[str, asyncio.Lock] = {}
_history_tasks: dict[str, asyncio.Task] = {}
_IMG_ID = re.compile(r"^[A-Za-z0-9_\-]{6,80}$")

_METHODS = typing.get_args(SatelliteObservation.model_fields["method"].annotation)
SUBPIXEL_METHOD = "subpixel_unmixing" if "subpixel_unmixing" in _METHODS else "detection_only"


def _settings():
    return get_settings()


def _cache_path(name: str) -> Path:
    return _settings().data_dir / "cache" / name


def image_file(image_id: str) -> Path | None:
    """Path of a Blackstar-served image (overview / scene / upload) or None. Rejects path tricks."""
    if not _IMG_ID.match(image_id):
        return None
    p = _settings().data_dir / "imagery" / f"{image_id}.png"
    return p if p.exists() else None


def _img_url(image_id: str) -> str:
    return f"/api/imagery/{image_id}.png"


# ---------------------------------------------------------------------------
# Sun geometry helpers
# ---------------------------------------------------------------------------


def infer_time_from_azimuth(day: datetime, lat: float, lon: float, azimuth: float) -> tuple[datetime, float, float]:
    """Find the UTC time on `day` whose solar azimuth best matches `azimuth` (daylight only)."""
    base = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    best = None
    for minute in range(0, 24 * 60, 2):
        t = base + timedelta(minutes=minute)
        el, az = solar_position(t, lat, lon)
        if el < 10:
            continue
        diff = abs(((az - azimuth) + 180) % 360 - 180)
        if best is None or diff < best[0]:
            best = (diff, t, el, az)
    if best is None:
        raise ValueError("no daylight solution")
    return best[1], best[2], best[0]


# ---------------------------------------------------------------------------
# Tier 1 — NAIP
# ---------------------------------------------------------------------------


def _bright_fraction(ov_gray: np.ndarray, ov_valid: np.ndarray, ov_bbox, tile) -> float:
    h, w = ov_gray.shape
    minx, miny, maxx, maxy = ov_bbox
    x0 = int((tile[0] - minx) / (maxx - minx) * w)
    x1 = int(math.ceil((tile[2] - minx) / (maxx - minx) * w))
    y0 = int((maxy - tile[3]) / (maxy - miny) * h)
    y1 = int(math.ceil((maxy - tile[1]) / (maxy - miny) * h))
    g = ov_gray[max(0, y0):y1, max(0, x0):x1]
    v = ov_valid[max(0, y0):y1, max(0, x0):x1]
    if not v.any():
        return 0.0
    return float((g[v] > 0.85).mean())


async def _naip_year(asset, year: str, items: list[NaipItem], bbox) -> dict:
    """Measure every verified floating-roof tank in bbox for one NAIP flight year. Cached on disk."""
    cp = _cache_path(f"orbital_naip_{asset.id}_{year}_{stable_id(bbox)}.json")
    if cp.exists():
        d = json.loads(cp.read_text())
        if d.get("version") == ALGO_VERSION:
            return d
    native = min(it.gsd_m for it in items)
    target_gsd = max(native, 0.6)
    acquired = max(it.acquired for it in items)
    placeholder = all(it.placeholder_time for it in items)
    lat = (bbox[1] + bbox[3]) / 2
    lon = (bbox[0] + bbox[2]) / 2

    # Overview (UI + tile pre-filter)
    ov, ov_gsd = await NAIP.mosaic(items, bbox, gsd_m=max(target_gsd, max(bbox_size_m(bbox)) / 2048))
    ov_id = f"naipov_{stable_id(asset.id, year, bbox)}"
    save_png(ov, _settings().data_dir / "imagery" / f"{ov_id}.png")
    ov_gray_raw, ov_valid = gray_from_rgba(ov)
    lo, hi = stretch_params(ov_gray_raw, ov_valid)  # one stretch per flight, applied to every tile
    ov_gray = apply_stretch(ov_gray_raw, lo, hi)
    oh, ow = ov_gray.shape

    tiles = [t for t in NAIP.tiles(bbox, target_gsd) if _bright_fraction(ov_gray, ov_valid, bbox, t) >= 0.002]

    async def load_tile(tile):
        arr, gsd = await NAIP.mosaic(items, tile, target_gsd)
        g, v = gray_from_rgba(arr)
        return apply_stretch(g, lo, hi), v, gsd

    # Pass 1: detect tanks + per-tile shadow azimuth
    pass1 = []
    for tile in tiles:
        g, v, gsd = await load_tile(tile)
        if v.mean() < 0.05:
            continue
        circles = await asyncio.to_thread(detect_tanks, g, v, gsd, (30.0, 125.0), False)
        gnan = np.where(v, g, np.nan).astype(np.float32)
        deduped = dedupe_circles(circles)
        az, spread = await asyncio.to_thread(empirical_sun_azimuth, gnan, deduped)
        pass1.append((tile, gsd, circles, az, len(deduped)))
    tile_az = [a for _, _, c, a, n in pass1 if a is not None for _ in range(max(1, n))]
    global_az = circular_median_deg(tile_az) if tile_az else None

    caveats: list[str] = []
    sun_el = None
    acq_note = None
    if global_az is not None:
        if placeholder:
            t_inf, sun_el, err = infer_time_from_azimuth(acquired, lat, lon, global_az)
            acq_note = (f"NAIP metadata gives only the flight date (time field is a placeholder). Shadow-derived sun "
                        f"azimuth {global_az:.0f}° implies ≈{t_inf:%H:%M} UTC, sun elevation ≈{sun_el:.0f}° "
                        f"(azimuth fit error {err:.1f}°).")
            caveats.append(acq_note)
        else:
            sun_el, _ = solar_position(acquired, lat, lon)
    else:
        caveats.append("Could not derive sun direction from shadows; no per-tank measurement possible.")

    # Pass 2: measure along per-tank axes
    geo: list[dict] = []
    qualities, consistencies, heights = [], [], []
    for tile, gsd, circles, _, _ in pass1:
        g, v, gsd = await load_tile(tile)
        res = await asyncio.to_thread(analyze_array, g, v, gsd, f"{asset.id}:{year}", sun_el, global_az, True,
                                      circles)
        qualities.append(res.image_quality)
        if res.measurement_consistency:
            consistencies.append(res.measurement_consistency)
        if res.implied_shell_height_m:
            heights.append(res.implied_shell_height_m)
        th, tw = g.shape
        for t in res.tanks:
            tlon = tile[0] + t.center_px[0] / tw * (tile[2] - tile[0])
            tlat = tile[3] - t.center_px[1] / th * (tile[3] - tile[1])
            margin = min(t.center_px[0], t.center_px[1], tw - t.center_px[0], th - t.center_px[1])
            geo.append({"lon": tlon, "lat": tlat, "m": t.model_dump(), "margin": margin})
    # de-duplicate tanks seen in overlapping tiles (keep the most central copy)
    geo.sort(key=lambda x: -x["margin"])
    kept: list[dict] = []
    mx = 111_320 * math.cos(math.radians(lat))
    for gt in geo:
        d = gt["m"]["diameter_m"]
        if any(math.hypot((gt["lon"] - k["lon"]) * mx, (gt["lat"] - k["lat"]) * 110_540) < 0.5 * d for k in kept):
            continue
        kept.append(gt)

    shell_h = float(np.median(heights)) if heights else None
    if shell_h is not None and 9.0 <= shell_h <= 22.0:
        height_used, height_src = shell_h, f"image-implied median shell height {shell_h:.1f} m"
    else:
        height_used, height_src = DEFAULT_TANK_HEIGHT_M, (
            f"default {DEFAULT_TANK_HEIGHT_M} m shell height (image-implied value "
            f"{'unavailable' if shell_h is None else f'{shell_h:.1f} m out of plausible range'})")
    caveats.append(f"Capacity uses {height_src}; volumes are tank-shell volumes, not certified working capacity.")
    caveats.append("Aerial lean (relief displacement) is cancelled by measuring both shadows along each tank's own "
                   "shadow axis; mixed lit-wall cases remain a residual error source.")

    measurements: list[TankMeasurement] = []
    geo_tanks = []
    cap_total = cap_fill = 0.0
    minx, miny, maxx, maxy = bbox
    for k in kept:
        m = TankMeasurement(**k["m"])
        cx = (k["lon"] - minx) / (maxx - minx) * ow
        cy = (maxy - k["lat"]) / (maxy - miny) * oh
        r_ov = m.diameter_m / 2 / ov_gsd
        measurements.append(m.model_copy(update={"center_px": (round(cx, 1), round(cy, 1)),
                                                 "radius_px": round(r_ov, 2)}))
        geo_tanks.append({"tank_id": m.tank_id, "lon": k["lon"], "lat": k["lat"], "diameter_m": m.diameter_m,
                          "fill": m.fill_fraction, "measurable": m.measurable})
        if m.measurable and m.fill_fraction is not None:
            cap = tank_capacity_bbl(m.diameter_m, height_used)
            cap_total += cap
            cap_fill += cap * m.fill_fraction
    n_meas = sum(1 for m in measurements if m.measurable)
    est_fill = cap_fill / cap_total if cap_total else None
    quality = float(np.mean(qualities)) if qualities else 0.0
    consistency = float(np.median(consistencies)) if consistencies else 0.0
    scene = ImageryScene(id=ov_id, collection=f"naip-{year}", acquired_at=acquired, bbox=bbox,
                         cloud_cover=None, gsd_m=native,
                         sun_elevation_deg=round(sun_el, 2) if sun_el is not None else None,
                         sun_azimuth_deg=round(global_az, 2) if global_az is not None else None,
                         image_url=_img_url(ov_id), source=NAIP.source(items[0]))
    result = {
        "version": ALGO_VERSION, "year": year, "asset_id": asset.id, "acquired": acquired.isoformat(),
        "scene": scene.model_dump(mode="json"), "items": [it.id for it in items],
        "tiles_processed": len(pass1), "tanks_detected": len(measurements), "tanks_measured": n_meas,
        "measurements": [m.model_dump(mode="json") for m in measurements], "geo_tanks": geo_tanks,
        "est_fill_fraction": est_fill, "measured_capacity_bbl": cap_total, "est_inventory_bbl": cap_fill,
        "image_quality": quality, "measurement_consistency": consistency, "sun_azimuth": global_az,
        "sun_elevation": sun_el, "implied_shell_height_m": shell_h, "height_used_m": height_used,
        "caveats": caveats, "overview_gsd_m": ov_gsd, "target_gsd_m": target_gsd,
        "radiometric_stretch": [lo, hi],
    }
    cp.write_text(json.dumps(result))
    return result


def _match_change(new: dict, old: dict) -> dict:
    lat = sum(t["lat"] for t in new["geo_tanks"]) / max(1, len(new["geo_tanks"]))
    mx = 111_320 * math.cos(math.radians(lat or 35))
    h = new["height_used_m"]
    deltas, dv, cap_sum = [], 0.0, 0.0
    for t in new["geo_tanks"]:
        if not t["measurable"] or t["fill"] is None:
            continue
        best = None
        for o in old["geo_tanks"]:
            if not o["measurable"] or o["fill"] is None:
                continue
            d = math.hypot((t["lon"] - o["lon"]) * mx, (t["lat"] - o["lat"]) * 110_540)
            if d < 0.3 * t["diameter_m"] and (best is None or d < best[0]):
                best = (d, o)
        if best:
            delta = t["fill"] - best[1]["fill"]
            deltas.append(delta)
            cap = tank_capacity_bbl(t["diameter_m"], h)
            dv += delta * cap
            cap_sum += cap
    if not deltas:
        return {"matched": 0, "mean_delta_fill": None, "delta_bbl": None, "sign_agreement": None}
    arr = np.array(deltas)
    # capacity-weighted so the fill change and the barrel change always agree in sign
    return {"matched": len(deltas), "mean_delta_fill": dv / cap_sum if cap_sum else None,
            "unweighted_mean_delta_fill": float(arr.mean()), "delta_bbl": dv,
            "sign_agreement": float(max((arr > 0).mean(), (arr < 0).mean()))}


def _naip_observation(asset, y: dict, older: dict | None, cal_term: float, cal_note: str) -> SatelliteObservation:
    caveats = list(y["caveats"]) + [cal_note]
    change = _match_change(y, older) if older else None
    coverage = y["tanks_measured"] / max(1, y["tanks_detected"])
    conf = y["image_quality"] * coverage * max(0.0, y["measurement_consistency"]) * cal_term
    if change and change["matched"]:
        caveats.append(f"Change vs NAIP {older['year']}: {change['matched']} tanks matched; "
                       f"{change['sign_agreement']:.0%} agree on direction.")
    status = "observed" if y["tanks_measured"] >= 3 and y["est_fill_fraction"] is not None else "inconclusive"
    return SatelliteObservation(
        id=f"obs:{stable_id(asset.id, 'naip', y['year'])}", asset_id=asset.id, scene_ids=y["items"],
        method="floating_roof_shadow" if y["tanks_measured"] else "detection_only",
        observed_at=datetime.fromisoformat(y["acquired"]),
        compared_to=datetime.fromisoformat(older["acquired"]) if older else None,
        tanks_detected=y["tanks_detected"], tanks_measured=y["tanks_measured"],
        measurements=[TankMeasurement(**m) for m in y["measurements"]],
        est_fill_fraction=round(y["est_fill_fraction"], 4) if y["est_fill_fraction"] is not None else None,
        est_fill_change=round(change["mean_delta_fill"], 4) if change and change["mean_delta_fill"] is not None else None,
        est_volume_change_bbl=round(change["delta_bbl"]) if change and change["delta_bbl"] is not None else None,
        image_quality=round(y["image_quality"], 3), cloud_cover=None,
        visibility_note=(f"NAIP aerial orthoimagery {y['year']} at {y['scene']['gsd_m']:g} m (analysed at "
                         f"{y['target_gsd_m']:g} m); flown leaf-on, cloud-free by USDA specification. "
                         f"{y['tiles_processed']} tiles analysed."),
        confidence=round(max(0.0, min(1.0, conf)), 3), status=status, caveats=caveats,
        evidence_urls=[f"https://planetarycomputer.microsoft.com/api/stac/v1/collections/naip/items/{i}"
                       for i in y["items"]],
        source=NAIP.source(NaipItem(id=y["items"][0], acquired=datetime.fromisoformat(y["acquired"]), year=y["year"],
                                    gsd_m=y["scene"]["gsd_m"], bbox=tuple(y["scene"]["bbox"]), state=None,
                                    placeholder_time=False)),
    )


def _lock(key: str) -> asyncio.Lock:
    return _locks.setdefault(key, asyncio.Lock())


async def naip_years(asset, max_years: int, bbox=None) -> tuple[list[dict], dict[str, str]]:
    bbox = tuple(bbox or asset.bbox)
    errors: dict[str, str] = {}
    try:
        items = await NAIP.search(bbox)
    except ProviderUnavailable as e:
        return [], {"naip": e.detail}
    groups = NAIP.by_year(items)
    out = []
    for year, its in list(groups.items())[:max_years]:
        try:
            async with _lock(f"{asset.id}:{year}:{bbox}"):
                out.append(await _naip_year(asset, year, its, bbox))
        except Exception as e:  # noqa: BLE001 — one bad year must not sink the assessment
            log.exception("NAIP %s %s failed", asset.id, year)
            errors[f"naip_{year}"] = f"{type(e).__name__}: {e}"
    return out, errors


async def build_naip_history(asset_id: str, max_years: int = 6) -> dict:
    asset = ASSETS[asset_id]
    years, errors = await naip_years(asset, max_years)
    return {"years": [y["year"] for y in years], "errors": errors}


def _start_history(asset_id: str) -> None:
    t = _history_tasks.get(asset_id)
    if t is None or t.done():
        _history_tasks[asset_id] = asyncio.create_task(build_naip_history(asset_id))


def _cached_years(asset, bbox) -> list[dict]:
    out = []
    for p in _settings().data_dir.joinpath("cache").glob(f"orbital_naip_{asset.id}_*_{stable_id(tuple(bbox))}.json"):
        d = json.loads(p.read_text())
        if d.get("version") == ALGO_VERSION:
            out.append(d)
    return sorted(out, key=lambda d: d["acquired"], reverse=True)


# ---------------------------------------------------------------------------
# Tier 2 — Sentinel-2 sub-pixel
# ---------------------------------------------------------------------------


async def _s2_tier(asset, naip_latest: dict | None, max_scenes: int = 6) -> tuple[list[ImageryScene], list[dict], str]:
    st = COPERNICUS.status()
    if st.state in (ProviderState.unconfigured, ProviderState.disabled):
        return [], [], f"{st.state.value}: {st.detail}"
    if not naip_latest or not naip_latest["geo_tanks"]:
        return [], [], "needs NAIP-derived tank geometry first"
    tanks = [GeoTank(t["tank_id"], t["lon"], t["lat"], t["diameter_m"], t["fill"]) for t in naip_latest["geo_tanks"]]
    scenes = await COPERNICUS.search(tuple(asset.bbox), days=45, max_cloud=30, limit=20)
    results = []
    out_scenes = []
    for sc in scenes[:max_scenes]:
        try:
            refl_png = await COPERNICUS.render_reflectance(sc)
            img = np.asarray(Image.open(io.BytesIO(refl_png))).astype(np.float32)
            refl = np.where(img > 0, img / 10000.0, np.nan)
            out_gsd = bbox_size_m(sc.bbox)[0] / refl.shape[1]
            h_used = naip_latest["height_used_m"]
            u = await asyncio.to_thread(unmix_scene, refl, sc.bbox, out_gsd, tanks, sc.sun_elevation_deg,
                                        sc.sun_azimuth_deg, h_used, f"NAIP {naip_latest['year']} ({h_used:.1f} m)")
            try:
                await COPERNICUS.render(sc)
                sc = sc.model_copy(update={"image_url": _img_url(COPERNICUS.image_path_id(sc))})
            except ProviderUnavailable:
                pass
            results.append({"scene": sc, "unmix": u})
            out_scenes.append(sc)
        except ProviderUnavailable as e:
            results.append({"scene": sc, "unmix": {"refused": f"render failed: {e.detail}", "tanks": []}})
    return out_scenes, results, "ok"


def _s2_observation(asset, sc: ImageryScene, u: dict, cal_term: float, cal_note: str) -> SatelliteObservation:
    caveats = ["EXPERIMENTAL: Sentinel-2 10 m sub-pixel unmixing using NAIP tank geometry; R_lit/R_shadow are "
               "estimated in-scene.", cal_note]
    if SUBPIXEL_METHOD == "detection_only":
        caveats.insert(0, "Method: subpixel_unmixing (schema has no dedicated literal yet).")
    if u.get("refused"):
        return SatelliteObservation(
            id=f"obs:{stable_id(asset.id, sc.id)}", asset_id=asset.id, scene_ids=[sc.id], method="availability_only",
            observed_at=sc.acquired_at, tanks_detected=len(u.get("tanks", [])), tanks_measured=0,
            image_quality=0.0, cloud_cover=sc.cloud_cover, visibility_note=f"Scene cloud cover {sc.cloud_cover}%.",
            confidence=0.0, status="inconclusive", caveats=caveats + [u["refused"]], source=sc.source)
    good = [t for t in u["tanks"] if t.get("fill") is not None]
    cap = [tank_capacity_bbl(t["diameter_m"], u["shell_height_m"]) for t in good]
    agg = sum(c * t["fill"] for c, t in zip(cap, good)) / sum(cap) if cap else None
    band = float(np.mean([t["fill_high"] - t["fill_low"] for t in good])) if good else 1.0
    coverage = len(good) / max(1, len(u["tanks"]))
    quality = coverage * max(0.0, 1 - (sc.cloud_cover or 0) / 100)
    conf = quality * max(0.0, 1 - band) * cal_term
    caveats.append(f"Per-tank uncertainty band (R_lit p90–p99) averages ±{band / 2:.2f} fill.")
    caveats.append(f"Expected outer shadow {u['l_out_m']:.1f} m ({u['l_out_native_px']:.2f} native px) at sun "
                   f"elevation {u['sun_elevation']:.0f}°.")
    meas = [TankMeasurement(tank_id=t["tank_id"], center_px=(0.0, 0.0), radius_px=t["diameter_m"] / 2 / 10.0,
                            diameter_m=t["diameter_m"], fill_fraction=round(t["fill"], 3), measurable=True,
                            reason=f"band {t['fill_low']:.2f}–{t['fill_high']:.2f}") for t in good]
    return SatelliteObservation(
        id=f"obs:{stable_id(asset.id, sc.id)}", asset_id=asset.id, scene_ids=[sc.id], method=SUBPIXEL_METHOD,
        observed_at=sc.acquired_at, tanks_detected=len(u["tanks"]), tanks_measured=len(good), measurements=meas,
        est_fill_fraction=round(agg, 4) if agg is not None else None, image_quality=round(quality, 3),
        cloud_cover=sc.cloud_cover, visibility_note=f"Sentinel-2 L2A, scene cloud {sc.cloud_cover}%, SCL-masked.",
        confidence=round(max(0.0, min(1.0, conf)), 3),
        status="observed" if cal_term >= 0.6 and agg is not None else "inconclusive",
        caveats=caveats, evidence_urls=["https://browser.dataspace.copernicus.eu/"], source=sc.source)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def orbital_assessment(asset_id: str, naip_years_now: int = 2, include_s2: bool = True,
                             bbox: tuple[float, float, float, float] | None = None) -> dict:
    asset = ASSETS.get(asset_id)
    if asset is None:
        raise KeyError(asset_id)
    bbox = tuple(bbox or asset.bbox)
    errors: dict[str, str] = {}
    ladder: list[dict] = []

    years, errs = await naip_years(asset, naip_years_now, bbox)
    errors.update(errs)
    if bbox == tuple(asset.bbox):
        _start_history(asset_id)
    all_years = _cached_years(asset, bbox) or years

    # Calibration of NAIP fills vs EIA
    naip_obs_pts = [(datetime.fromisoformat(y["acquired"]), y["est_fill_fraction"], f"NAIP {y['year']}")
                    for y in all_years if y["est_fill_fraction"] is not None]
    cal_naip = await calibrate(asset_id, naip_obs_pts, _EIA)
    term, note = calibration_term(cal_naip)

    observations: list[SatelliteObservation] = []
    scenes: list[ImageryScene] = []
    for i, y in enumerate(all_years):
        older = all_years[i + 1] if i + 1 < len(all_years) else None
        observations.append(_naip_observation(asset, y, older, term, note))
        scenes.append(ImageryScene(**y["scene"]))
    latest = all_years[0] if all_years else None
    ladder.append({"tier": 1, "provider": "naip", "gsd_m": latest["scene"]["gsd_m"] if latest else None,
                   "status": "measured" if latest and latest["tanks_measured"] else ("error" if errs else "no_data"),
                   "detail": (f"{len(all_years)} NAIP flight years analysed; latest {latest['year']}: "
                              f"{latest['tanks_measured']}/{latest['tanks_detected']} tanks measured."
                              if latest else "No NAIP imagery analysed."),
                   "revisit": "~2–3 years (state flight cycle)"})

    # Tier 2
    cal_s2 = {"status": "not_run"}
    if include_s2:
        try:
            s2_scenes, s2_results, s2_state = await _s2_tier(asset, latest)
        except ProviderUnavailable as e:
            s2_scenes, s2_results, s2_state = [], [], f"error: {e.detail}"
            errors["copernicus"] = e.detail
        pts = []
        for r in s2_results:
            u = r["unmix"]
            good = [t for t in u.get("tanks", []) if t.get("fill") is not None]
            if not u.get("refused") and good:
                cap = [tank_capacity_bbl(t["diameter_m"], u["shell_height_m"]) for t in good]
                pts.append((r["scene"].acquired_at, sum(c * t["fill"] for c, t in zip(cap, good)) / sum(cap),
                            f"S2 {r['scene'].acquired_at:%Y-%m-%d}"))
        cal_s2 = await calibrate(asset_id, pts, _EIA) if pts else {"status": "no_observations"}
        s2_term, s2_note = calibration_term(cal_s2)
        for r in s2_results:
            observations.append(_s2_observation(asset, r["scene"], r["unmix"], s2_term, s2_note))
        scenes.extend(s2_scenes)
        refused = sum(1 for r in s2_results if r["unmix"].get("refused"))
        ladder.append({"tier": 2, "provider": "copernicus", "gsd_m": 10.0,
                       "status": ("estimated" if s2_results and refused < len(s2_results)
                                  else ("refused" if s2_results else s2_state)),
                       "detail": (f"{len(s2_results)} scenes, {refused} refused (sun/cloud/contrast)."
                                  if s2_results else s2_state),
                       "revisit": "~5 days", "experimental": True})

    # Tier 3
    try:
        cov = await UMBRA.coverage(bbox)
    except ProviderUnavailable as e:
        cov = {"status": "error", "detail": e.detail, "items": []}
        errors["umbra"] = e.detail
    ladder.append({"tier": 3, "provider": "umbra", "gsd_m": 0.5, "status": cov["status"], "detail": cov["detail"],
                   "items": cov.get("items", [])[:10], "revisit": "ad hoc open-data collects"})
    # Tier 4
    ladder.append({"tier": 4, "provider": "upload", "gsd_m": MAX_GSD_FOR_SHADOW_M,
                   "status": "available", "revisit": "on demand",
                   "detail": "Upload licensed VHR imagery (≤2 m GSD, e.g. SkySat / WorldView / Pléiades) for "
                             "per-tank measurement."})

    observations.sort(key=lambda o: o.observed_at, reverse=True)
    return {"asset": asset, "scenes": scenes, "observations": observations, "ladder": ladder,
            "calibration": {"naip": cal_naip, "sentinel2": cal_s2}, "errors": errors,
            "history_build": "running" if (asset_id in _history_tasks and not _history_tasks[asset_id].done())
            else "idle"}


async def analyze_upload(png: bytes, gsd_m: float, bbox, acquired_at: datetime, sun_elevation: float | None = None,
                         sun_azimuth: float | None = None, asset_id: str | None = None) -> SatelliteObservation:
    """Tier 4: per-tank measurement on analyst-supplied imagery (must be north-up over `bbox`)."""
    gray, valid = load_gray(png)
    gray = apply_stretch(gray, *stretch_params(gray, valid))
    bbox = tuple(bbox)
    lat, lon = (bbox[1] + bbox[3]) / 2, (bbox[0] + bbox[2]) / 2
    caveats = []
    if sun_elevation is None or sun_azimuth is None:
        el, az = solar_position(acquired_at, lat, lon)
        sun_elevation = sun_elevation if sun_elevation is not None else el
        sun_azimuth = sun_azimuth if sun_azimuth is not None else az
        caveats.append(f"Sun angles computed from acquired_at ({sun_elevation:.0f}° el, {sun_azimuth:.0f}° az).")
    image_id = f"upload_{stable_id(png[:4096], len(png), acquired_at.isoformat())}"
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    img.save(_settings().data_dir / "imagery" / f"{image_id}.png")
    res = await asyncio.to_thread(analyze_array, gray, valid, gsd_m, image_id, sun_elevation, sun_azimuth, True)
    caveats += res.caveats
    measured = [t for t in res.tanks if t.measurable and t.fill_fraction is not None]
    h = res.implied_shell_height_m if res.implied_shell_height_m and 9 <= res.implied_shell_height_m <= 22 \
        else DEFAULT_TANK_HEIGHT_M
    cap = [tank_capacity_bbl(t.diameter_m, h) for t in measured]
    agg = sum(c * t.fill_fraction for c, t in zip(cap, measured)) / sum(cap) if cap else None
    term, note = 0.5, "Uncalibrated upload; confidence halved by policy until paired with an official inventory."
    caveats.append(note)
    coverage = len(measured) / max(1, len(res.tanks))
    conf = res.image_quality * coverage * res.measurement_consistency * term
    return SatelliteObservation(
        id=f"obs:{image_id}", asset_id=asset_id or "upload", scene_ids=[image_id],
        method="floating_roof_shadow" if gsd_m <= MAX_GSD_FOR_SHADOW_M else "detection_only",
        observed_at=acquired_at, tanks_detected=len(res.tanks), tanks_measured=len(measured), measurements=res.tanks,
        est_fill_fraction=round(agg, 4) if agg is not None else None, image_quality=res.image_quality,
        cloud_cover=round(res.brightness_cloud_fraction * 100, 1),
        visibility_note=f"Uploaded image {gray.shape[1]}×{gray.shape[0]} px at {gsd_m:g} m.",
        confidence=round(max(0.0, min(1.0, conf)), 3),
        status="observed" if len(measured) >= 3 else "inconclusive", caveats=caveats,
        evidence_urls=[_img_url(image_id)],
        source=SourceRef(provider="upload", name="Analyst-supplied imagery", url=_img_url(image_id),
                         observed_at=acquired_at, fetched_at=utcnow(), mode="live", quality=0.7))
