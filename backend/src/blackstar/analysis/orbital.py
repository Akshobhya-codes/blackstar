"""Floating-roof tank inventory estimation from optical imagery.

Geometry
--------
A floating roof rides on the liquid. The fixed tank wall (height H) casts two
shadows when the sun is at elevation θ:

* outer shadow, on the ground on the anti-sun side:       L_out = H / tan θ
* inner shadow, on the roof just inside the sun-side rim: L_in  = (H − h) / tan θ

where h is the roof height (≈ liquid level). Hence the fill fraction

    f = h / H = 1 − L_in / L_out

which needs neither θ nor H. In plan view both shadow boundaries are arcs of the
rim circle translated by L along the anti-sun direction, so along *every* chord
parallel to the sun direction the dark run length equals L. We measure many
chords per tank and take the median, which also gives a per-tank dispersion.

Resolution: both runs must span several pixels, i.e. GSD ≲ 2 m (NAIP 0.3–0.6 m,
commercial VHR). Coarser imagery (Sentinel-2, 10 m) is handled by the sub-pixel
unmixing model in `orbital/unmixing.py`, which reuses `crescent_shadow_fraction`.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field

import numpy as np
from PIL import Image
from skimage import feature, filters, transform

from ..schemas import TankMeasurement, stable_id

MAX_GSD_FOR_SHADOW_M = 2.0
TANK_DIAMETER_RANGE_M = (20.0, 125.0)
DEFAULT_TANK_HEIGHT_M = 14.6  # ~48 ft shell; used ONLY when shell height cannot be inferred from the image
M3_TO_BBL = 6.28981
DETECT_GSD_M = 2.0  # working resolution for circle detection


# ---------------------------------------------------------------------------
# Pure geometry
# ---------------------------------------------------------------------------


def circle_overlap_area(r: float, d: float) -> float:
    """Intersection area of two circles of equal radius r whose centres are d apart."""
    if d >= 2 * r:
        return 0.0
    if d <= 0:
        return math.pi * r * r
    return 2 * r * r * math.acos(d / (2 * r)) - (d / 2) * math.sqrt(4 * r * r - d * d)


def crescent_shadow_fraction(r: float, shadow_len: float) -> float:
    """Fraction of a roof disk (radius r) covered by the rim's shadow translated by shadow_len."""
    return 1.0 - circle_overlap_area(r, max(0.0, shadow_len)) / (math.pi * r * r)


def invert_crescent(r: float, s: float, tol: float = 1e-6) -> float:
    """Inverse of crescent_shadow_fraction in shadow_len (monotonic on [0, 2r])."""
    s = min(max(s, 0.0), 1.0)
    lo, hi = 0.0, 2 * r
    for _ in range(80):
        mid = (lo + hi) / 2
        if crescent_shadow_fraction(r, mid) < s:
            lo = mid
        else:
            hi = mid
        if hi - lo < tol:
            break
    return (lo + hi) / 2


def fill_from_shadows(inner_len: float, outer_len: float) -> float | None:
    if outer_len <= 0:
        return None
    return max(0.0, min(1.0, 1.0 - inner_len / outer_len))


def tank_capacity_bbl(diameter_m: float, height_m: float = DEFAULT_TANK_HEIGHT_M) -> float:
    return math.pi * (diameter_m / 2) ** 2 * height_m * M3_TO_BBL


def az_vector(azimuth_deg: float) -> tuple[float, float]:
    """Unit vector pointing toward azimuth (clockwise from north) in image coords (north up, y down)."""
    a = math.radians(azimuth_deg)
    return math.sin(a), -math.cos(a)


def circular_median_deg(angles: list[float]) -> float | None:
    if not angles:
        return None
    a = np.radians(np.array(angles))
    mean = math.degrees(math.atan2(np.sin(a).mean(), np.cos(a).mean())) % 360
    # robust: re-centre on mean and take the linear median of residuals
    res = ((np.array(angles) - mean + 180) % 360) - 180
    return (mean + float(np.median(res))) % 360


# ---------------------------------------------------------------------------
# Image helpers
# ---------------------------------------------------------------------------


def load_gray(png: bytes) -> tuple[np.ndarray, np.ndarray]:
    img = Image.open(io.BytesIO(png))
    if img.mode in ("I;16", "I;16B", "I"):
        arr = np.asarray(img).astype(np.float32)
        valid = arr > 0
        return arr / 10000.0, valid
    arr = np.asarray(img.convert("RGBA")).astype(np.float32) / 255.0
    return gray_from_rgba(arr)


def gray_from_rgba(arr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    rgb, alpha = arr[..., :3], arr[..., 3]
    gray = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    return gray.astype(np.float32), alpha > 0.5


def stretch_params(gray: np.ndarray, valid: np.ndarray, lo_pct: float | None = None,
                   hi_pct: float = 99.7) -> tuple[float, float]:
    """Linear radiometric normalization parameters. NAIP flights differ in exposure/processing
    (e.g. Cushing 2021 p99.9≈0.79 vs 2025≈0.99); detection thresholds assume a stretched range.
    Fill estimates are shadow-length ratios, invariant to a linear stretch."""
    v = gray[valid] if valid.any() else gray.ravel()
    # gain-only by default: offsets amplify ground texture and add false detections
    lo = float(np.percentile(v, lo_pct)) if lo_pct is not None else 0.0
    hi = float(np.percentile(v, hi_pct))
    return lo, max(hi, lo + 1e-3)


def apply_stretch(gray: np.ndarray, lo: float, hi: float) -> np.ndarray:
    return np.clip((gray - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)


def image_quality(gray: np.ndarray, valid: np.ndarray, gsd: float) -> tuple[float, float, float, float]:
    """(quality 0..1, valid fraction, contrast, bright/cloud-like fraction). Purely image-derived."""
    v = gray[valid] if valid.any() else gray.ravel()
    valid_frac = float(valid.mean())
    cloud_frac = float((v > 0.92).mean()) if v.size else 1.0
    contrast = float(np.std(v)) if v.size else 0.0
    res_factor = 1.0 if gsd <= 0.6 else max(0.2, 1 - (gsd - 0.6) / 12)
    q = min(1.0, valid_frac / 0.6) * (1 - min(1.0, cloud_frac * 2)) * min(1.0, contrast / 0.10) * res_factor
    return max(0.0, min(1.0, q)), valid_frac, contrast, cloud_frac


def _bilinear(gray: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    h, w = gray.shape
    xs = np.clip(xs, 0, w - 1.001)
    ys = np.clip(ys, 0, h - 1.001)
    x0, y0 = np.floor(xs).astype(int), np.floor(ys).astype(int)
    fx, fy = xs - x0, ys - y0
    return (gray[y0, x0] * (1 - fx) * (1 - fy) + gray[y0, x0 + 1] * fx * (1 - fy)
            + gray[y0 + 1, x0] * (1 - fx) * fy + gray[y0 + 1, x0 + 1] * fx * fy)


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------


@dataclass
class Circle:
    cx: float
    cy: float
    r: float
    score: float


def detect_tanks(gray: np.ndarray, valid: np.ndarray, gsd_m: float,
                 diameter_range_m: tuple[float, float] = (30.0, 125.0), dedupe: bool = True) -> list[Circle]:
    """Circular tank rims: Canny + Hough at ~2 m working resolution, then verified at full
    resolution by (a) gradient support around the rim, (b) a roof brighter than the scene
    median and (c) a dark outer-shadow band — clutter (yards, trees, ponds) fails these."""
    scale = max(1.0, DETECT_GSD_M / gsd_m)
    if scale > 1.0:
        small = transform.rescale(gray, 1 / scale, anti_aliasing=True, preserve_range=True).astype(np.float32)
        vsmall = transform.rescale(valid.astype(np.float32), 1 / scale, order=0) > 0.5
    else:
        small, vsmall = gray, valid
    wg = gsd_m * scale
    rmin = max(3, int(diameter_range_m[0] / 2 / wg))
    rmax = max(rmin + 1, int(math.ceil(diameter_range_m[1] / 2 / wg)))
    edges = feature.canny(small, sigma=1.2, low_threshold=0.04, high_threshold=0.10) & vsmall
    radii = np.arange(rmin, rmax + 1)
    acc = transform.hough_circle(edges, radii, normalize=True)
    _, cxs, cys, rs = transform.hough_circle_peaks(
        acc, radii, min_xdistance=max(3, rmin // 2), min_ydistance=max(3, rmin // 2),
        threshold=0.4, total_num_peaks=400)
    ground = float(np.median(gray[valid])) if valid.any() else 0.5
    th = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    # 1) cheap screen at working resolution with relaxed thresholds
    grad_s = filters.sobel(filters.gaussian(small, 1.0)) * scale  # gradient per full-res pixel equivalent
    survivors = []
    for cx, cy, r in zip(cxs, cys, rs):
        cs = Circle(float(cx), float(cy), float(r), float(acc[int(r - rmin), cy, cx]))
        if verify_tank(small, vsmall, grad_s, ground, cs, th, relaxed=True) is not None:
            survivors.append(cs)
    # 2) refine + strict verification at full resolution on survivors only
    grad = filters.sobel(filters.gaussian(gray, 1.0))
    cands: list[tuple[float, Circle]] = []
    for cs in survivors:
        c = Circle(cs.cx * scale, cs.cy * scale, cs.r * scale, cs.score)
        if scale > 1.0:
            for _ in range(3):  # iterate: each pass re-centres the search band on the improved estimate
                nc = _refine_fit(grad, c)
                moved = math.hypot(nc.cx - c.cx, nc.cy - c.cy) + abs(nc.r - c.r)
                c = nc
                if moved < 0.5:
                    break
        v = verify_tank(gray, valid, grad, ground, c, th)
        if v is None:
            continue
        cands.append((v, c))
    for v, c in cands:
        c.score = round(v, 3)
    circles = [c for _, c in cands]
    return dedupe_circles(circles) if dedupe else circles


def dedupe_circles(circles: list[Circle], sun_azimuth: float | None = None) -> list[Circle]:
    """Collapse overlapping candidates (rim, ground-shadow far arc, lit lens) to one per tank.
    Without a sun direction: keep the strongest. With one: among comparably strong overlapping
    candidates keep the most sun-ward — the rim T is displaced sun-ward of the ground-shadow arc
    C_far by (lean + L_out·s) and of the lit lens, so this picks the rim even for near-empty tanks."""
    ordered = sorted(circles, key=lambda c: -(c.score * c.r))
    groups: list[list[Circle]] = []
    for c in ordered:
        for g in groups:
            if any(math.hypot(c.cx - o.cx, c.cy - o.cy) < 0.75 * (c.r + o.r) for o in g):
                g.append(c)
                break
        else:
            groups.append([c])
    out = []
    for g in groups:
        if sun_azimuth is None or len(g) == 1:
            out.append(g[0])
            continue
        sx, sy = az_vector(sun_azimuth)
        best = max(o.score for o in g)
        strong = [o for o in g if o.score >= 0.6 * best]
        out.append(max(strong, key=lambda o: o.cx * sx + o.cy * sy))
    return out


def verify_tank(gray, valid, grad, ground, c: "Circle", th, relaxed: bool = False) -> float | None:
    """Return a 0..1 verification score or None if the candidate is not a tank."""
    h, w = gray.shape
    if c.cx - c.r < 0 or c.cy - c.r < 0 or c.cx + c.r >= w or c.cy + c.r >= h:
        return None  # partially outside tile; measured in a neighbouring tile
    if not valid[int(c.cy), int(c.cx)]:
        return None
    g = np.max([_bilinear(grad, c.cx + rr * np.cos(th), c.cy + rr * np.sin(th))
                for rr in np.arange(c.r - 3, c.r + 3.1, 1.5)], axis=0)
    support = float((g > 0.06).mean())
    y0, y1 = int(max(0, c.cy - c.r)), int(min(h, c.cy + c.r + 1))
    x0, x1 = int(max(0, c.cx - c.r)), int(min(w, c.cx + c.r + 1))
    yy, xx = np.ogrid[y0:y1, x0:x1]
    disk = (xx - c.cx) ** 2 + (yy - c.cy) ** 2 <= (0.9 * c.r) ** 2
    vals = gray[y0:y1, x0:x1][disk]
    if vals.size < 20:
        return None
    roof = float(np.percentile(vals, 80)) - ground
    ring = np.array([_bilinear(gray, c.cx + rr * np.cos(th), c.cy + rr * np.sin(th))
                     for rr in (c.r * 1.1, c.r * 1.2, c.r * 1.3)]).mean(0)
    ring = np.convolve(np.r_[ring[-3:], ring, ring[:3]], np.ones(7) / 7, "same")[3:-3]
    shadow = float(np.median(ring) - ring.min())
    if relaxed:
        if support < 0.6 or roof < 0.12 or shadow < 0.08:
            return None
    elif support < 0.85 or roof < 0.2 or shadow < 0.12:
        return None
    return min(1.0, support * min(1.0, roof / 0.3) * min(1.0, shadow / 0.25))


def _refine_fit(grad: np.ndarray, c: Circle, n: int = 90) -> Circle:
    """Sub-working-resolution refinement: along n rays take the radius of peak gradient within
    ±15 % of r, then robust least-squares (Kåsa) circle fit with one round of outlier rejection."""
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    rr = np.linspace(c.r * 0.8, c.r * 1.25, 37)
    xs = c.cx + np.outer(rr, np.cos(th))
    ys = c.cy + np.outer(rr, np.sin(th))
    g = _bilinear(grad, xs.ravel(), ys.ravel()).reshape(xs.shape)
    # outermost local gradient maximum ≥ 50 % of the ray's peak: the rim is the tank top's OUTER edge;
    # stronger inner edges (lit-roof / inner-shadow boundary) must not pull the fit inward
    gmax = g.max(axis=0)
    is_peak = np.zeros_like(g, bool)
    is_peak[1:-1] = (g[1:-1] >= g[:-2]) & (g[1:-1] >= g[2:])
    is_peak &= g >= 0.5 * gmax[None, :]
    idx = np.arange(g.shape[0])[:, None]
    k = np.where(is_peak, idx, -1).max(axis=0)
    k = np.where(k < 0, np.argmax(g, axis=0), k)
    strong = g[k, np.arange(n)] > 0.04
    px, py = xs[k, np.arange(n)][strong], ys[k, np.arange(n)][strong]
    if px.size < n * 0.5:
        return c
    for _ in range(2):
        A = np.c_[2 * px, 2 * py, np.ones_like(px)]
        b = px ** 2 + py ** 2
        sol, *_ = np.linalg.lstsq(A, b, rcond=None)
        cx, cy = sol[0], sol[1]
        r = math.sqrt(max(sol[2] + cx * cx + cy * cy, 1e-6))
        res = np.abs(np.hypot(px - cx, py - cy) - r)
        keep = res < max(1.5, 2.5 * np.median(res))
        if keep.all():
            break
        px, py = px[keep], py[keep]
        if px.size < n * 0.4:
            return c
    if math.hypot(cx - c.cx, cy - c.cy) > c.r * 0.35 or not (0.8 * c.r < r < 1.2 * c.r):
        return c
    return Circle(float(cx), float(cy), float(r), c.score)


def _refine(gray: np.ndarray, valid: np.ndarray, c: Circle, gsd_m: float) -> Circle:
    """Local full-resolution Hough to sharpen centre/radius (sub-2 m)."""
    if gsd_m >= DETECT_GSD_M:
        return c
    pad = int(c.r * 1.35) + 4
    x0, y0 = max(0, int(c.cx) - pad), max(0, int(c.cy) - pad)
    x1, y1 = min(gray.shape[1], int(c.cx) + pad), min(gray.shape[0], int(c.cy) + pad)
    win = gray[y0:y1, x0:x1]
    if win.size == 0 or min(win.shape) < 10:
        return c
    edges = feature.canny(win, sigma=1.5, low_threshold=0.04, high_threshold=0.10) & valid[y0:y1, x0:x1]
    radii = np.arange(max(3, int(c.r * 0.88)), int(c.r * 1.12) + 2)
    acc = transform.hough_circle(edges, radii, normalize=True)
    _, cxs, cys, rs = transform.hough_circle_peaks(acc, radii, total_num_peaks=1)
    if not len(cxs):
        return c
    nc = Circle(x0 + float(cxs[0]), y0 + float(cys[0]), float(rs[0]), c.score)
    if math.hypot(nc.cx - c.cx, nc.cy - c.cy) > c.r * 0.35:
        return c
    return nc


def _plateau_center(angs: np.ndarray, p: np.ndarray, frac: float = 0.3) -> float:
    """Circular centroid of the darkest plateau of a brightness-vs-angle profile (robust to ties)."""
    lo, mid = float(np.min(p)), float(np.median(p))
    sel = p <= lo + frac * max(mid - lo, 1e-6)
    a = np.radians(angs[sel])
    wts = (lo + frac * max(mid - lo, 1e-6) - p[sel]) + 1e-6
    return math.degrees(math.atan2(float((np.sin(a) * wts).sum()), float((np.cos(a) * wts).sum()))) % 360


# ---------------------------------------------------------------------------
# Sun direction from the image itself
# ---------------------------------------------------------------------------


def empirical_sun_azimuth(gray: np.ndarray, circles: list[Circle]) -> tuple[float | None, float | None]:
    """Sun azimuth (deg) from where the darkest band just outside each tank lies (outer shadow
    is on the anti-sun side). Returns (azimuth, circular spread in deg) or (None, None)."""
    angs = np.arange(0, 360, 5.0)
    votes: list[float] = []
    for c in circles:
        if c.r < 4:
            continue
        prof = []
        for a in angs:
            dx, dy = az_vector(a)
            ts = np.linspace(c.r * 1.06, c.r * 1.30, 6)
            prof.append(float(np.nanmean(_bilinear(gray, c.cx + ts * dx, c.cy + ts * dy))))
        p = np.array(prof)
        if np.isnan(p).mean() > 0.1:
            continue  # tank touches no-data; direction unreliable
        p = np.nan_to_num(p, nan=float(np.nanmax(p)))
        p = np.convolve(np.r_[p[-3:], p, p[:3]], np.ones(7) / 7, mode="same")[3:-3]
        if p.max() - p.min() < 0.06:
            continue  # no clear shadow (fixed roof / occluded)
        anti_sun = _plateau_center(angs, p)
        votes.append((anti_sun + 180) % 360)
    if len(votes) < 3:
        return None, None
    med = circular_median_deg(votes)
    res = ((np.array(votes) - med + 180) % 360) - 180
    return med, float(np.median(np.abs(res)))


# ---------------------------------------------------------------------------
# Measurement
# ---------------------------------------------------------------------------


def _dark_run(vals: np.ndarray, thresh: float, step: float, start_tol: int, gap: int = 2) -> float | None:
    """Contiguous dark run length; None if the walk hits no-data (NaN) before the run ends."""
    run, started, misses = 0.0, False, 0
    for i, v in enumerate(vals):
        if np.isnan(v):
            return None if started or i <= start_tol else run
        if v < thresh:
            started = True
            run += step + misses * step
            misses = 0
        elif started:
            misses += 1
            if misses > gap:
                break
        elif i > start_tol:
            break
    return run


def tank_axis(gray: np.ndarray, c: "Circle", hint_sun_az: float | None, window: float = 30.0) -> float | None:
    """Per-tank sun-ward axis (deg). The outer dark band lies along −(w + L_out·s) where w is the
    aerial lean of the tank top; measuring both shadows along this per-tank axis cancels lean."""
    if hint_sun_az is None:
        angs = np.arange(0, 360, 2.0)
    else:
        anti = (hint_sun_az + 180) % 360
        angs = (anti + np.arange(-window, window + 0.1, 2.0)) % 360
    prof = []
    for a in angs:
        dx, dy = az_vector(a)
        ts = np.linspace(c.r * 1.04, c.r * 1.20, 5)
        prof.append(float(np.nanmean(_bilinear(gray, c.cx + ts * dx, c.cy + ts * dy))))
    p = np.array(prof)
    if np.all(np.isnan(p)):
        return None
    k = 5
    p = np.convolve(np.r_[np.full(k // 2, np.nan_to_num(p[0])), np.nan_to_num(p, nan=1.0),
                          np.full(k // 2, np.nan_to_num(p[-1]))], np.ones(k) / k, mode="valid")
    return float((_plateau_center(angs, p) + 180) % 360)


def measure_tank(gray: np.ndarray, c: "Circle", axis_az: float, n_chords: int = 9) -> dict:
    """Median inner/outer shadow lengths (px) across chords parallel to the per-tank axis.
    `gray` must have NaN at no-data pixels."""
    sx, sy = az_vector(axis_az)  # sun-ward along the tank axis
    px, py = -sy, sx
    step = 0.5
    ring_t = np.linspace(0, 2 * math.pi, 120, endpoint=False)
    outer_ring = np.concatenate([_bilinear(gray, c.cx + rr * np.cos(ring_t), c.cy + rr * np.sin(ring_t))
                                 for rr in (c.r * 1.12, c.r * 1.25, c.r * 1.4)])
    outer_ring = outer_ring[~np.isnan(outer_ring)]
    h, w = gray.shape
    y0, y1 = int(max(0, c.cy - c.r)), int(min(h, c.cy + c.r + 1))
    x0, x1 = int(max(0, c.cx - c.r)), int(min(w, c.cx + c.r + 1))
    yy, xx = np.ogrid[y0:y1, x0:x1]
    disk = (xx - c.cx) ** 2 + (yy - c.cy) ** 2 <= (c.r * 0.92) ** 2
    disk_vals = gray[y0:y1, x0:x1][disk]
    disk_vals = disk_vals[~np.isnan(disk_vals)]
    if outer_ring.size < 30 or disk_vals.size < 30:
        return {"inner": 0.0, "outer": 0.0, "iqr_inner": 0.0, "iqr_outer": 0.0, "contrast_in": 0.0,
                "contrast_out": 0.0, "nodata": True}
    lit_roof = float(np.percentile(disk_vals, 80))
    ground = float(np.median(outer_ring))
    dark_out = float(np.percentile(outer_ring, 5))
    dark_in = float(np.percentile(disk_vals, 5))
    thr_out = (ground + dark_out) / 2
    thr_in = (lit_roof + dark_in) / 2
    inner_runs, outer_runs = [], []
    nodata = 0
    for k in np.linspace(-0.55, 0.55, n_chords):
        u = k * c.r
        half = math.sqrt(max(c.r * c.r - u * u, 0))
        ox, oy = c.cx + u * px, c.cy + u * py
        ts = np.arange(half + 1.0, -half, -step)
        ri = _dark_run(_bilinear(gray, ox + ts * sx, oy + ts * sy), thr_in, step, int(0.10 * c.r / step) + 4)
        ts = np.arange(-half + 1.0, -half - 2.5 * c.r, -step)
        ro = _dark_run(_bilinear(gray, ox + ts * sx, oy + ts * sy), thr_out, step, int(0.10 * c.r / step) + 4)
        if ri is None or ro is None:
            nodata += 1
            continue
        inner_runs.append(ri)
        outer_runs.append(ro)
    if len(outer_runs) < max(3, n_chords // 2):
        return {"inner": 0.0, "outer": 0.0, "iqr_inner": 0.0, "iqr_outer": 0.0, "contrast_in": 0.0,
                "contrast_out": 0.0, "nodata": True}
    inner, outer = float(np.median(inner_runs)), float(np.median(outer_runs))
    return {"inner": inner, "outer": outer,
            "iqr_inner": float(np.percentile(inner_runs, 75) - np.percentile(inner_runs, 25)),
            "iqr_outer": float(np.percentile(outer_runs, 75) - np.percentile(outer_runs, 25)),
            "contrast_in": lit_roof - dark_in, "contrast_out": ground - dark_out, "nodata": False}


@dataclass
class ImageAnalysis:
    tanks: list[TankMeasurement]
    circles: list[Circle]
    image_quality: float
    valid_fraction: float
    contrast: float
    brightness_cloud_fraction: float
    gsd_m: float
    method: str
    sun_azimuth_used: float | None
    sun_azimuth_empirical: float | None
    sun_azimuth_spread: float | None
    implied_shell_height_m: float | None
    measurement_consistency: float  # 0..1 from chord dispersion
    caveats: list[str] = field(default_factory=list)


def analyze_array(gray: np.ndarray, valid: np.ndarray, gsd_m: float, scene_id: str,
                  sun_elevation: float | None = None, sun_azimuth: float | None = None,
                  trust_sun_angles: bool = True, circles: list[Circle] | None = None) -> ImageAnalysis:
    q, valid_frac, contrast, cloud_frac = image_quality(gray, valid, gsd_m)
    caveats: list[str] = []
    if circles is None:
        circles = detect_tanks(gray, valid, gsd_m, dedupe=False)
    gnan = np.where(valid, gray, np.nan).astype(np.float32)
    emp_az, emp_spread = empirical_sun_azimuth(gnan, dedupe_circles(circles))
    az_used = sun_azimuth if (sun_azimuth is not None and trust_sun_angles) else emp_az
    if sun_azimuth is not None and emp_az is not None:
        diff = abs(((sun_azimuth - emp_az) + 180) % 360 - 180)
        if diff > 25:
            caveats.append(f"Metadata sun azimuth {sun_azimuth:.0f}° disagrees with shadow-derived {emp_az:.0f}° "
                           f"by {diff:.0f}°; using shadow-derived value.")
            az_used = emp_az
    can_measure = gsd_m <= MAX_GSD_FOR_SHADOW_M and az_used is not None
    circles = dedupe_circles(circles, az_used)
    if gsd_m > MAX_GSD_FOR_SHADOW_M:
        caveats.append(f"GSD {gsd_m:g} m exceeds {MAX_GSD_FOR_SHADOW_M:g} m: shadows not resolvable per tank "
                       "(detection only; see Sentinel-2 sub-pixel tier).")
    if az_used is None and gsd_m <= MAX_GSD_FOR_SHADOW_M:
        caveats.append("Sun direction unknown and not derivable from shadows (<3 tanks with clear shadows).")
    if sun_elevation is not None and sun_elevation > 70:
        caveats.append(f"Sun elevation {sun_elevation:.0f}°: shadows very short; measurement noise high.")
    if cloud_frac > 0.1:
        caveats.append(f"~{cloud_frac:.0%} of valid pixels saturated/cloud-like.")

    axes: list[float] = []
    tanks: list[TankMeasurement] = []
    heights: list[float] = []
    dispersions: list[float] = []
    for c in circles:
        d_m = 2 * c.r * gsd_m
        tid = stable_id(scene_id, round(c.cx), round(c.cy))
        if not can_measure:
            tanks.append(TankMeasurement(tank_id=tid, center_px=(c.cx, c.cy), radius_px=c.r, diameter_m=round(d_m, 1),
                                         measurable=False, reason="resolution or sun direction insufficient"))
            continue
        axis = tank_axis(gnan, c, az_used)
        if axis is None:
            tanks.append(TankMeasurement(tank_id=tid, center_px=(c.cx, c.cy), radius_px=c.r, diameter_m=round(d_m, 1),
                                         measurable=False, reason="no shadow axis"))
            continue
        m = measure_tank(gnan, c, axis)
        if m.get("nodata"):
            tanks.append(TankMeasurement(tank_id=tid, center_px=(c.cx, c.cy), radius_px=c.r, diameter_m=round(d_m, 1),
                                         measurable=False, reason="shadow runs reach image no-data edge"))
            continue
        axes.append(axis)
        if m["outer"] * gsd_m < 3.0 or m["contrast_out"] < 0.05:
            tanks.append(TankMeasurement(tank_id=tid, center_px=(c.cx, c.cy), radius_px=c.r, diameter_m=round(d_m, 1),
                                         inner_shadow_px=round(m["inner"], 2), outer_shadow_px=round(m["outer"], 2),
                                         measurable=False, reason="no clear outer shadow (fixed roof/occluded)"))
            continue
        if m["inner"] > m["outer"] * 1.25:
            tanks.append(TankMeasurement(tank_id=tid, center_px=(c.cx, c.cy), radius_px=c.r, diameter_m=round(d_m, 1),
                                         inner_shadow_px=round(m["inner"], 2), outer_shadow_px=round(m["outer"], 2),
                                         measurable=False, reason="inner shadow longer than outer (inconsistent geometry)"))
            continue
        fill = fill_from_shadows(m["inner"], m["outer"])
        disp = (m["iqr_inner"] + m["iqr_outer"]) / max(m["outer"], 1.0)
        dispersions.append(disp)
        if sun_elevation is not None:
            heights.append(m["outer"] * gsd_m * math.tan(math.radians(sun_elevation)))
        tanks.append(TankMeasurement(tank_id=tid, center_px=(c.cx, c.cy), radius_px=c.r, diameter_m=round(d_m, 1),
                                     inner_shadow_px=round(m["inner"], 2), outer_shadow_px=round(m["outer"], 2),
                                     fill_fraction=round(fill, 3) if fill is not None else None, measurable=True))
    implied_h = float(np.median(heights)) if heights else None
    consistency = float(max(0.0, 1 - np.median(dispersions))) if dispersions else 0.0
    return ImageAnalysis(tanks=tanks, circles=circles, image_quality=round(q, 3), valid_fraction=valid_frac,
                         contrast=contrast, brightness_cloud_fraction=cloud_frac, gsd_m=gsd_m,
                         method="floating_roof_shadow" if can_measure else "detection_only",
                         sun_azimuth_used=az_used, sun_azimuth_empirical=emp_az, sun_azimuth_spread=emp_spread,
                         implied_shell_height_m=implied_h, measurement_consistency=round(consistency, 3),
                         caveats=caveats)


def analyze_image(png: bytes, gsd_m: float, sun_elevation: float | None, sun_azimuth: float | None,
                  scene_id: str) -> ImageAnalysis:
    gray, valid = load_gray(png)
    return analyze_array(gray, valid, gsd_m, scene_id, sun_elevation, sun_azimuth)


def compare(a: ImageAnalysis, b: ImageAnalysis, match_px: float = 3.0,
            height_m: float = DEFAULT_TANK_HEIGHT_M) -> dict:
    """Match measurable tanks between newer (a) and older (b) analyses (same pixel grid); return fill deltas."""
    pairs = []
    for ta in a.tanks:
        if not ta.measurable:
            continue
        best = None
        for tb in b.tanks:
            if not tb.measurable:
                continue
            dist = math.dist(ta.center_px, tb.center_px)
            if dist <= max(match_px, ta.radius_px * 0.3) and (best is None or dist < best[1]):
                best = (tb, dist)
        if best:
            tb = best[0]
            delta = (ta.fill_fraction or 0) - (tb.fill_fraction or 0)
            pairs.append({"tank_id": ta.tank_id, "delta_fill": delta,
                          "delta_bbl": delta * tank_capacity_bbl(ta.diameter_m, height_m)})
    if not pairs:
        return {"pairs": [], "mean_delta_fill": None, "total_delta_bbl": None, "consistency": 0.0}
    deltas = np.array([p["delta_fill"] for p in pairs])
    sign_agree = float(max((deltas > 0).mean(), (deltas < 0).mean()))
    return {"pairs": pairs, "mean_delta_fill": float(deltas.mean()),
            "total_delta_bbl": float(sum(p["delta_bbl"] for p in pairs)), "consistency": sign_agree}
