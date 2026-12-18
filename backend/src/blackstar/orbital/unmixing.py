"""EXPERIMENTAL — Sentinel-2 (10 m) sub-pixel floating-roof unmixing.

Sentinel-2 cannot resolve a 2–6 m shadow, but it *does* see the shadow's effect
on a tank's average brightness. With the tank geometry known exactly from NAIP
(centre, diameter) and the sun position known from the acquisition time:

    B_disk = R_lit · (1 − s) + R_shadow · s,     s = crescent_shadow_fraction(r, L_in)
    L_in   = invert_crescent(r, s),               fill = 1 − L_in / L_out,  L_out = H / tan θ

R_lit and R_shadow are not known a priori. They are estimated from the *same
scene*: R_shadow from the anti-sun outer-shadow zone of every tank, R_lit from the
upper tail of tank-disk brightness. Varying the R_lit percentile gives an
uncertainty band. Nothing here is calibrated until `calibration.py` pairs the
aggregate with EIA weekly stocks; outputs say so.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..analysis.orbital import az_vector, crescent_shadow_fraction, invert_crescent

NATIVE_GSD_M = 10.0


@dataclass
class GeoTank:
    tank_id: str
    lon: float
    lat: float
    diameter_m: float
    naip_fill: float | None = None


def lonlat_to_px(lon: float, lat: float, bbox, w: int, h: int) -> tuple[float, float]:
    minx, miny, maxx, maxy = bbox
    return (lon - minx) / (maxx - minx) * w, (maxy - lat) / (maxy - miny) * h


def _disk_mean(img: np.ndarray, cx: float, cy: float, r: float) -> tuple[float, float]:
    """(mean over disk, fraction of disk masked)."""
    h, w = img.shape
    y0, y1 = int(max(0, cy - r - 1)), int(min(h, cy + r + 2))
    x0, x1 = int(max(0, cx - r - 1)), int(min(w, cx + r + 2))
    yy, xx = np.ogrid[y0:y1, x0:x1]
    m = (xx + 0.5 - cx) ** 2 + (yy + 0.5 - cy) ** 2 <= r * r
    v = img[y0:y1, x0:x1][m]
    if v.size == 0:
        return float("nan"), 1.0
    bad = np.isnan(v)
    return (float(np.nanmean(v)) if (~bad).any() else float("nan")), float(bad.mean())


def _zone_mean(img: np.ndarray, cx, cy, r, ux, uy, d0, d1) -> float:
    """Mean over the band r+d0..r+d1 in direction (ux,uy), ±45° wide."""
    h, w = img.shape
    rr = r + d1 + 2
    y0, y1 = int(max(0, cy - rr)), int(min(h, cy + rr + 1))
    x0, x1 = int(max(0, cx - rr)), int(min(w, cx + rr + 1))
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
    dist = np.hypot(dx, dy)
    cosang = (dx * ux + dy * uy) / np.maximum(dist, 1e-6)
    m = (dist >= r + d0) & (dist <= r + d1) & (cosang > math.cos(math.radians(45)))
    v = img[y0:y1, x0:x1][m]
    return float(np.nanmean(v)) if v.size and (~np.isnan(v)).any() else float("nan")


def unmix_scene(refl: np.ndarray, bbox, out_gsd_m: float, tanks: list[GeoTank], sun_elevation: float,
                sun_azimuth: float, shell_height_m: float, height_source: str) -> dict:
    """refl: float reflectance with NaN where masked. Returns per-tank fills + aggregate + reasons."""
    h, w = refl.shape
    l_out_m = shell_height_m / math.tan(math.radians(max(sun_elevation, 1e-3)))
    out: dict = {"l_out_m": l_out_m, "l_out_native_px": l_out_m / NATIVE_GSD_M, "sun_elevation": sun_elevation,
                 "sun_azimuth": sun_azimuth, "shell_height_m": shell_height_m, "height_source": height_source,
                 "tanks": [], "refused": None}
    if l_out_m / NATIVE_GSD_M < 1.0:
        out["refused"] = (f"Expected outer shadow {l_out_m:.1f} m is under one 10 m pixel at sun elevation "
                          f"{sun_elevation:.0f}°: brightness change from fill is below the sensor's resolving power.")
        return out
    sx, sy = az_vector(sun_azimuth)
    disk, masked, shadow_z, ground_z, geo = [], [], [], [], []
    for t in tanks:
        cx, cy = lonlat_to_px(t.lon, t.lat, bbox, w, h)
        r = t.diameter_m / 2 / out_gsd_m
        if not (r < cx < w - r and r < cy < h - r):
            continue
        m, fm = _disk_mean(refl, cx, cy, r * 0.95)
        lo = l_out_m / out_gsd_m
        disk.append(m)
        masked.append(fm)
        shadow_z.append(_zone_mean(refl, cx, cy, r, -sx, -sy, 0.0, max(1.0, lo)))
        ground_z.append(_zone_mean(refl, cx, cy, r, sx, sy, r * 0.2, r * 0.8))
        geo.append((t, r))
    disk_a = np.array(disk)
    ok = (~np.isnan(disk_a)) & (np.array(masked) < 0.1) if disk else np.array([], dtype=bool)
    if ok.sum() < 5:
        out["refused"] = f"Only {int(ok.sum())} cloud-free tank disks in scene (need ≥5 for in-scene calibration)."
        return out
    r_shadow = float(np.nanmedian(np.array(shadow_z)[ok]))
    ground = float(np.nanmedian(np.array(ground_z)[ok]))
    estimates = {}
    for pct in (90, 95, 99):
        r_lit = float(np.percentile(disk_a[ok], pct))
        if r_lit - r_shadow <= 0.01:
            out["refused"] = "Tank disks are not brighter than shadow zones (no contrast to unmix)."
            return out
        fills = []
        for (t, r), b, good in zip(geo, disk_a, ok):
            if not good:
                fills.append(None)
                continue
            s = min(1.0, max(0.0, (r_lit - b) / (r_lit - r_shadow)))
            l_in = invert_crescent(t.diameter_m / 2, s)  # metres (r given in metres)
            fills.append(max(0.0, min(1.0, 1 - l_in / l_out_m)))
        estimates[pct] = fills
    for i, ((t, r), good) in enumerate(zip(geo, ok)):
        if not good:
            out["tanks"].append({"tank_id": t.tank_id, "fill": None, "reason": "cloud/no-data over tank"})
            continue
        vals = [estimates[p][i] for p in (90, 95, 99)]
        out["tanks"].append({"tank_id": t.tank_id, "fill": estimates[95][i], "fill_low": min(vals),
                             "fill_high": max(vals), "disk_refl": float(disk_a[i]), "diameter_m": t.diameter_m,
                             "naip_fill": t.naip_fill})
    out.update({"r_shadow": r_shadow, "ground": ground, "r_lit_p95": float(np.percentile(disk_a[ok], 95)),
                "tanks_used": int(ok.sum())})
    return out


def shadow_fraction_for_fill(diameter_m: float, fill: float, l_out_m: float) -> float:
    """Forward model helper (tests / diagnostics)."""
    return crescent_shadow_fraction(diameter_m / 2, (1 - fill) * l_out_m)
