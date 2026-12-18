"""Orbital ladder tests: pure geometry, a synthetic floating-roof tank with known fill,
sub-pixel unmixing round-trip, sun geometry, and (opt-in) live NAIP STAC."""

from __future__ import annotations

import asyncio
import io
import math
import os
from datetime import datetime, timezone

import numpy as np
import pytest
from PIL import Image

from blackstar.analysis.orbital import (analyze_array, circle_overlap_area, crescent_shadow_fraction,
                                        fill_from_shadows, invert_crescent)
from blackstar.orbital.service import infer_time_from_azimuth
from blackstar.orbital.unmixing import GeoTank, shadow_fraction_for_fill, unmix_scene
from blackstar.providers.satellite import solar_position


def test_circle_overlap_limits():
    r = 10.0
    assert circle_overlap_area(r, 0) == pytest.approx(math.pi * r * r)
    assert circle_overlap_area(r, 2 * r) == 0
    assert circle_overlap_area(r, r) == pytest.approx(r * r * (2 * math.pi / 3 - math.sqrt(3) / 2), rel=1e-9)


@pytest.mark.parametrize("L", [0.0, 1.5, 7.0, 19.9])
def test_crescent_inversion_roundtrip(L):
    s = crescent_shadow_fraction(10.0, L)
    assert invert_crescent(10.0, s) == pytest.approx(L, abs=1e-4)


def test_fill_from_shadows():
    assert fill_from_shadows(0, 10) == 1.0
    assert fill_from_shadows(10, 10) == 0.0
    assert fill_from_shadows(4, 10) == pytest.approx(0.6)
    assert fill_from_shadows(1, 0) is None


def test_solar_position_sanity():
    # Cushing, OK near local solar noon on the June solstice: sun high in the south
    el, az = solar_position(datetime(2025, 6, 21, 18, 30, tzinfo=timezone.utc), 35.95, -96.75)
    assert 74 < el < 80 and 160 < az < 200
    # Same place, mid-morning in April: sun in the east-southeast
    el, az = solar_position(datetime(2025, 4, 15, 15, 0, tzinfo=timezone.utc), 35.95, -96.75)
    assert 30 < el < 55 and 90 < az < 140


def test_infer_time_from_azimuth_roundtrip():
    t = datetime(2025, 4, 15, 16, 10, tzinfo=timezone.utc)
    el, az = solar_position(t, 35.95, -96.75)
    t2, el2, err = infer_time_from_azimuth(t, 35.95, -96.75, az)
    assert abs((t2 - t).total_seconds()) < 300 and abs(el2 - el) < 1.5 and err < 1


def _synthetic_tank_scene(fill: float, sun_az: float = 110.0, gsd=0.5, r_m=30.0, l_out_m=16.0, lean_m=(3.0, -2.0)):
    """Render a top-down scene: ground, ground shadow, leaning tank top, roof with inner shadow."""
    n = 400
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32) + 0.5
    g = np.full((n, n), 0.6, np.float32)
    a = math.radians(sun_az)
    sx, sy = math.sin(a), -math.cos(a)  # toward sun
    r = r_m / gsd
    bx, by = n / 2, n / 2  # base centre
    lo = l_out_m / gsd
    lean = (lean_m[0] / gsd, lean_m[1] / gsd)
    top = (bx + lean[0], by + lean[1])
    # ground shadow: union of base disk swept toward anti-sun by l_out
    for k in np.linspace(0, 1, 60):
        cx, cy = bx - k * lo * sx, by - k * lo * sy
        g[(xx - cx) ** 2 + (yy - cy) ** 2 <= r * r] = 0.15
    # visible wall between base and top: the camera sees the face pointing back toward nadir (−lean);
    # it is sunlit when that face points toward the sun, shaded otherwise
    wall = 0.7 if (-lean[0] * sx - lean[1] * sy) > 0 else 0.2
    for k in np.linspace(0, 1, 30):
        cx, cy = bx + k * lean[0], by + k * lean[1]
        m = (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
        g[m] = wall
    # Roof at height f·H is imaged at B + f·lean; the rim's shadow on the roof plane is the rim circle
    # translated by L_in toward anti-sun, imaged at roof height: centre T − (1−f)·lean − L_in·s.
    l_in = (1 - fill) * lo
    top_disk = (xx - top[0]) ** 2 + (yy - top[1]) ** 2 <= r * r
    roof_c = (top[0] - (1 - fill) * lean[0], top[1] - (1 - fill) * lean[1])
    sh_c = (roof_c[0] - l_in * sx, roof_c[1] - l_in * sy)
    roof_disk = (xx - roof_c[0]) ** 2 + (yy - roof_c[1]) ** 2 <= r * r
    g[top_disk] = 0.18  # inside the rim: shadowed unless lit below
    lit = top_disk & roof_disk & ((xx - sh_c[0]) ** 2 + (yy - sh_c[1]) ** 2 <= r * r)
    g[lit] = 0.95
    # steel shell top / wind girder: thin lit ring at the rim (visible in real NAIP imagery)
    ring = top_disk & ((xx - top[0]) ** 2 + (yy - top[1]) ** 2 >= (r - 1.5) ** 2)
    g[ring] = 0.8
    return g, np.ones_like(g, bool)


@pytest.mark.parametrize("fill", [0.15, 0.35, 0.5, 0.8])
@pytest.mark.parametrize("lean", [(3.0, -2.0), (0.0, 0.0), (-4.0, 3.0)])
def test_synthetic_tank_fill_recovered_with_lean(fill, lean):
    """Target tank (top-left block) among mixed-fill neighbours, with aerial lean of the tank tops."""
    fills = [fill, 0.55, 0.7, 0.85, 0.45, 0.6]
    big = np.full((800, 1200), 0.6, np.float32)
    blocks = [(0, 0), (400, 0), (800, 0), (0, 400), (400, 400), (800, 400)]
    for f, (ox, oy) in zip(fills, blocks):
        g, _ = _synthetic_tank_scene(f, lean_m=lean)
        big[oy:oy + 400, ox:ox + 400] = g
    res = analyze_array(big, np.ones_like(big, bool), 0.5, "synthetic")
    assert res.sun_azimuth_empirical is not None
    target = min(res.tanks, key=lambda t: math.hypot(t.center_px[0] - 200, t.center_px[1] - 200))
    assert math.hypot(target.center_px[0] - (200 + lean[0] / 0.5), target.center_px[1] - (200 + lean[1] / 0.5)) < 6
    assert target.measurable, target.reason
    assert target.fill_fraction == pytest.approx(fill, abs=0.12)
    measured = [t for t in res.tanks if t.measurable]
    assert len(measured) >= 5


def test_unmixing_roundtrip_synthetic():
    """Forward-render 10 m pixels from known fills, then recover them."""
    gsd_out = 2.5
    n = 600
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float64) + 0.5
    img = np.full((n, n), 0.12)
    sun_el, sun_az, H = 35.0, 150.0, 14.6
    l_out = H / math.tan(math.radians(sun_el))
    a = math.radians(sun_az)
    sx, sy = math.sin(a), -math.cos(a)
    rng = np.random.default_rng(0)
    tanks, truth = [], []
    bbox = (-96.80, 35.90, -96.78, 35.9135)
    for i in range(12):
        cx, cy = 60 + (i % 4) * 140, 80 + (i // 4) * 180
        fill = float(rng.uniform(0.05, 0.95))
        d_m = 70.0
        r = d_m / 2 / gsd_out
        shadow_px = (1 - fill) * l_out / gsd_out
        disk = (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
        lit = disk & ((xx - (cx - shadow_px * sx)) ** 2 + (yy - (cy - shadow_px * sy)) ** 2 <= r * r)
        img[disk] = 0.05
        img[lit] = 0.45
        for k in np.linspace(0, 1, 30):  # ground shadow
            m = ((xx - (cx - k * l_out / gsd_out * sx)) ** 2 + (yy - (cy - k * l_out / gsd_out * sy)) ** 2 <= r * r) & ~disk
            img[m] = 0.05
        lon = bbox[0] + cx / n * (bbox[2] - bbox[0])
        lat = bbox[3] - cy / n * (bbox[3] - bbox[1])
        tanks.append(GeoTank(f"t{i}", lon, lat, d_m))
        truth.append(fill)
    # include a nearly full tank so the p95 lit estimate is meaningful
    u = unmix_scene(img, bbox, gsd_out, tanks, sun_el, sun_az, H, "test")
    assert u["refused"] is None
    est = [t["fill"] for t in u["tanks"]]
    err = np.abs(np.array(est) - np.array(truth))
    assert float(np.median(err)) < 0.15
    assert 0 < shadow_fraction_for_fill(70, 0.5, l_out) < 1


def test_unmixing_refuses_high_sun():
    img = np.full((100, 100), 0.2)
    u = unmix_scene(img, (0, 0, 0.01, 0.01), 2.5, [GeoTank("a", 0.005, 0.005, 60)], 80.0, 180.0, 14.6, "test")
    assert u["refused"] and "one 10 m pixel" in u["refused"]


@pytest.mark.skipif(not os.environ.get("BLACKSTAR_NETWORK_TESTS"), reason="set BLACKSTAR_NETWORK_TESTS=1 for live tests")
def test_naip_stac_live():
    from blackstar.providers.naip import NAIPProvider
    p = NAIPProvider()
    items = asyncio.run(p.search((-96.76, 35.94, -96.74, 35.956)))
    years = p.by_year(items)
    assert items and all(it.gsd_m <= 1.0 for it in items)
    assert any(int(y) >= 2023 for y in years)
