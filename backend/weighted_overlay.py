"""Weighted Overlay susceptibility engine using standardized spatial criteria & AHP weights."""

import math
from typing import Any, Optional

from .config import RISK_COLORS

STANDARDIZATION_VERSION = "1.0.0"
WEIGHTED_OVERLAY_METHOD = "weighted_linear_combination"


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, v))


def standardize_slope(slope_deg: Optional[float]) -> Optional[float]:
    """
    Nonlinear piecewise slope susceptibility transformation -> [0.0, 1.0].
    Gentle slopes (<8 deg) have low susceptibility; steep slopes (>=40 deg) approach 1.0.
    """
    if slope_deg is None or not math.isfinite(float(slope_deg)):
        return None
    s = float(slope_deg)
    if s < 0.0:
        return None
    if s <= 8.0:
        return round(0.05 + (s / 8.0) * 0.15, 4)
    if s <= 25.0:
        return round(0.20 + ((s - 8.0) / 17.0) * 0.40, 4)
    if s <= 40.0:
        return round(0.60 + ((s - 25.0) / 15.0) * 0.35, 4)
    return round(min(1.0, 0.95 + ((s - 40.0) / 20.0) * 0.05), 4)


def standardize_elevation(elev_m: Optional[float], min_elev: float, max_elev: float) -> Optional[float]:
    """
    Relative relief standardization -> [0.0, 1.0].
    Mid-to-upper escarpment elevations carry higher susceptibility than flat valley floors.
    """
    if elev_m is None or not math.isfinite(float(elev_m)):
        return None
    span = max(50.0, float(max_elev) - float(min_elev))
    rel = _clamp01((float(elev_m) - float(min_elev)) / span)
    # Mild nonlinear curve emphasizing mid-upper relief
    return round(_clamp01(0.15 + 0.85 * (rel ** 0.85)), 4)


def standardize_drainage_convergence(convergence: Optional[float]) -> Optional[float]:
    """
    Topographic convergence (neighbor_mean - z) standardization -> [0.0, 1.0].
    Positive convergence indicates concave hollows/drainage concentration (higher susceptibility);
    negative indicates convex ridges (lower susceptibility).
    """
    if convergence is None or not math.isfinite(float(convergence)):
        return None
    norm = _clamp01((float(convergence) + 120.0) / 240.0)
    return round(0.10 + 0.90 * norm, 4)


def standardize_lulc_proxy(cell: dict[str, Any]) -> Optional[float]:
    """
    Explicit deterministic spatial proxy for Land Use / Land Cover -> [0.0, 1.0].
    Not a real LULC raster dataset; preserved for spatial baseline provenance.
    """
    lat = cell.get("lat")
    lng = cell.get("lng")
    slope = cell.get("slope")
    if lat is None or lng is None or slope is None:
        return None
    noise = math.sin(float(lat) * 55.0 + float(lng) * 40.0) * 0.5 + 0.5
    raw = 0.15 + (float(slope) / 55.0) * 0.45 + noise * 0.35
    return round(_clamp01(raw), 4)


def standardize_geology_proxy(cell: dict[str, Any], min_elev: float, max_elev: float) -> Optional[float]:
    """
    Use verified Macrostrat v2 geological unit lithology score when present on the cell;
    otherwise fall back to the deterministic topographic proxy.
    """
    if cell.get("geologyScore") is not None:
        return round(_clamp01(float(cell["geologyScore"])), 4)
    lat = cell.get("lat")
    lng = cell.get("lng")
    elev = cell.get("elev")
    if lat is None or lng is None or elev is None:
        return None
    span = max(50.0, float(max_elev) - float(min_elev))
    elev_norm = _clamp01((float(elev) - float(min_elev)) / span)
    noise = math.cos(float(lat) * 42.0 - float(lng) * 38.0) * 0.5 + 0.5
    raw = 0.20 + elev_norm * 0.40 + noise * 0.30
    return round(_clamp01(raw), 4)


def classify_susceptibility_score(score: Optional[float]) -> str:
    if score is None:
        return "Incomplete"
    if score >= 0.76:
        return "Very High"
    if score >= 0.59:
        return "High"
    if score >= 0.41:
        return "Moderate"
    if score >= 0.24:
        return "Low"
    return "Very Low"


def run_weighted_overlay(
    cells: list[dict[str, Any]],
    dem_stats: dict[str, Any],
    ahp_weights: dict[str, float],
    *,
    model_version: str = "ahp-wo-1.0.0",
) -> dict[str, Any]:
    """
    Execute Weighted Overlay S(x) = sum(w_i * C_i(x)) across spatially aligned grid cells.

    Missing-criteria policy: if any required criterion for a cell is None, the cell is marked
    incomplete=True and susceptibilityScore=None (never silently replaced with 0 or weight redistribution).
    """
    if not ahp_weights:
        raise ValueError("AHP weights must be provided.")
    weight_sum = sum(float(v) for v in ahp_weights.values())
    if abs(weight_sum - 1.0) > 1e-3:
        raise ValueError(f"AHP weights must sum to 1.0 (got {weight_sum:.6f}).")

    min_elev = float(dem_stats.get("minElev", 0.0))
    max_elev = float(dem_stats.get("maxElev", 100.0))

    complete_count = 0
    incomplete_count = 0
    excluded_count = 0
    cell_scores: list[float] = []

    for cell in cells:
        elev_val = cell.get("elev")
        if cell.get("riskExcluded") or (elev_val is not None and float(elev_val) <= 5.0):
            excluded_count += 1
            reason = cell.get("excludedReason") or (
                "Sea / Ocean (elev <= 0m)" if (elev_val is not None and float(elev_val) <= 0.0) else "Elevation <= 5m (No Risk)"
            )
            cell["riskExcluded"] = True
            cell["excludedReason"] = reason
            cell["isSeaOrOcean"] = bool(elev_val is not None and float(elev_val) <= 0.0)
            cell["standardizedCriteria"] = {}
            cell["missingCriteria"] = []
            cell["incomplete"] = False
            cell["susceptibilityScore"] = None
            cell["lsi"] = None
            cell["riskClass"] = "No Risk"
            cell["color"] = None
            cell["factors"] = {}
            continue

        cell["riskExcluded"] = False
        cell["excludedReason"] = None
        std_criteria = {
            "slope": standardize_slope(cell.get("slope")),
            "elevation": standardize_elevation(cell.get("elev"), min_elev, max_elev),
            "drainage": standardize_drainage_convergence(cell.get("convergence")),
            "lulc_proxy": standardize_lulc_proxy(cell),
            "geology_proxy": standardize_geology_proxy(cell, min_elev, max_elev),
        }

        missing = [k for k in ahp_weights if std_criteria.get(k) is None]
        if missing:
            incomplete_count += 1
            cell["standardizedCriteria"] = std_criteria
            cell["missingCriteria"] = missing
            cell["incomplete"] = True
            cell["susceptibilityScore"] = None
            cell["lsi"] = None
            cell["riskClass"] = "Incomplete"
            cell["color"] = "#64748b"
            continue

        s_val = sum(float(ahp_weights[k]) * float(std_criteria[k]) for k in ahp_weights)
        s_val = round(_clamp01(s_val), 4)
        lsi = round(1.0 + 4.0 * s_val, 2)
        r_cls = classify_susceptibility_score(s_val)

        complete_count += 1
        if cell.get("inside", True):
            cell_scores.append(s_val)

        cell["standardizedCriteria"] = std_criteria
        cell["missingCriteria"] = []
        cell["incomplete"] = False
        cell["susceptibilityScore"] = s_val
        cell["lsi"] = lsi
        cell["riskClass"] = r_cls
        cell["color"] = RISK_COLORS[r_cls]
        # Preserve 0-5 factor ratings for UI bars & backward compatibility
        cell["factors"] = {
            k: round(1.0 + 4.0 * float(std_criteria[k]), 2)
            for k in std_criteria
            if std_criteria[k] is not None
        }

    mean_s = round(sum(cell_scores) / len(cell_scores), 4) if cell_scores else None
    max_s = round(max(cell_scores), 4) if cell_scores else None

    return {
        "modelVersion": model_version,
        "standardizationVersion": STANDARDIZATION_VERSION,
        "method": WEIGHTED_OVERLAY_METHOD,
        "calibrated": False,
        "completeCells": complete_count,
        "incompleteCells": incomplete_count,
        "excludedCells": excluded_count,
        "meanSusceptibility": mean_s,
        "maxSusceptibility": max_s,
    }
