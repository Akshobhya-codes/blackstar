"""Empirical validation of satellite fill estimates against EIA weekly stocks.

Pairs each observation date with the EIA week that contains it (EIA weekly
periods are labelled by week-ending date) and fits stocks = a + b·fill. The
fit error — not a constant — is what Blackstar uses as the satellite
calibration term in confidence.
"""

from __future__ import annotations

import math
from datetime import date, datetime

import numpy as np

from ..providers.base import ProviderUnavailable

HUB_SERIES = {"cushing_ok": "cushing_stocks"}  # registry asset → EIA series key (physical.EIA_SERIES)


def _as_date(x) -> date:
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    return datetime.fromisoformat(str(x)[:10]).date()


async def calibrate(asset_id: str, observations: list[tuple[date | datetime, float, str]], eia) -> dict:
    """observations: [(obs_date, aggregate_fill, label)]. Returns pairs, fit and error metrics."""
    series_key = HUB_SERIES.get(asset_id)
    base = {"asset_id": asset_id, "series": series_key, "pairs": [], "fit": None, "n": 0}
    if not series_key:
        return base | {"status": "no_reference", "reason": f"No official inventory series mapped for {asset_id}."}
    if not observations:
        return base | {"status": "no_observations", "reason": "No measured satellite/aerial observations yet."}
    try:
        pts, src = await eia.series(series_key, length=800)
    except ProviderUnavailable as e:
        return base | {"status": "unavailable", "reason": f"EIA {e.state.value}: {e.detail}"}
    weekly = sorted((_as_date(p), v) for p, v in pts)
    pairs = []
    for od, fill, label in observations:
        d = _as_date(od)
        match = next(((p, v) for p, v in weekly if 0 <= (p - d).days <= 6), None)
        if match is None:
            continue
        pairs.append({"obs_date": d.isoformat(), "eia_week_ending": match[0].isoformat(), "fill": round(fill, 4),
                      "eia_kbbl": match[1], "label": label})
    out = base | {"pairs": pairs, "n": len(pairs), "eia_source": src.model_dump(mode="json")}
    if len(pairs) < 3:
        return out | {"status": "insufficient", "reason": f"{len(pairs)} paired dates; need ≥3 for a fit."}
    x = np.array([p["fill"] for p in pairs])
    y = np.array([p["eia_kbbl"] for p in pairs])
    if np.ptp(x) < 1e-6:
        return out | {"status": "degenerate", "reason": "All fill estimates identical."}
    b, a = np.polyfit(x, y, 1)
    pred = a + b * x
    rmse = float(math.sqrt(np.mean((y - pred) ** 2)))
    r = float(np.corrcoef(x, y)[0, 1])
    # leave-one-out error (honest out-of-sample estimate for small n)
    loo = []
    for i in range(len(x)):
        m = np.ones(len(x), bool)
        m[i] = False
        if np.ptp(x[m]) < 1e-6:
            continue
        bb, aa = np.polyfit(x[m], y[m], 1)
        loo.append(y[i] - (aa + bb * x[i]))
    loo_rmse = float(math.sqrt(np.mean(np.square(loo)))) if loo else None
    return out | {"status": "calibrated", "fit": {"intercept_kbbl": float(a), "slope_kbbl_per_fill": float(b)},
                  "r": round(r, 4), "r2": round(r * r, 4), "rmse_kbbl": round(rmse, 1),
                  "loo_rmse_kbbl": round(loo_rmse, 1) if loo_rmse is not None else None,
                  "eia_range_kbbl": [float(y.min()), float(y.max())],
                  "reason": "Linear fit of aerial/satellite fill vs EIA weekly stocks for the matching week."}


def calibration_term(cal: dict) -> tuple[float, str]:
    """Confidence multiplier derived from measured agreement with EIA; explicit when uncalibrated."""
    if cal.get("status") == "calibrated" and cal.get("r") is not None:
        r = cal["r"]
        if r <= 0:
            return 0.1, f"Fill estimates do not track EIA stocks (r={r:.2f}); confidence heavily penalised."
        n = cal["n"]
        shrink = n / (n + 3)  # small-sample shrinkage toward 0
        return max(0.1, r * r * shrink + 0.1), f"Calibrated vs EIA: r={r:.2f}, n={n}, LOO RMSE {cal.get('loo_rmse_kbbl')} kbbl."
    return 0.5, f"Uncalibrated ({cal.get('reason', 'no EIA pairing')}); confidence halved by policy until validated."
