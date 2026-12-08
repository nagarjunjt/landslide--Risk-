"""Two-stage Dynamic Landslide Risk & Forecast Engine (Stage B) with Multi-Point Spatial IDW."""

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .config import DEFAULT_DYNAMIC_MODEL_CONFIG, RISK_COLORS
from .rainfall_engine import compute_rainfall_accumulations


def _parse_utc(ts: str) -> datetime:
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def classify_hazard_score(score: float, thresholds: dict[str, float]) -> str:
    if score >= thresholds["very_high"]:
        return "Very High"
    if score >= thresholds["high"]:
        return "High"
    if score >= thresholds["moderate"]:
        return "Moderate"
    if score >= thresholds["low"]:
        return "Low"
    return "Very Low"


def compute_static_susceptibility_score(cell: dict[str, Any]) -> Optional[float]:
    """
    Extract authoritative Stage A Weighted Overlay susceptibility S(x) in [0.0, 1.0].
    Returns None if the cell is excluded (sea/ocean or elev <= 5m) or marked incomplete.
    """
    if cell.get("riskExcluded"):
        return None
    if cell.get("elev") is not None and float(cell["elev"]) <= 5.0:
        return None
    if cell.get("incomplete"):
        return None
    if cell.get("susceptibilityScore") is not None:
        return round(max(0.0, min(1.0, float(cell["susceptibilityScore"]))), 4)
    lsi = cell.get("lsi")
    if lsi is None:
        return None
    return round(max(0.0, min(1.0, (float(lsi) - 1.0) / 4.0)), 4)


def select_weather_sample_points(study_area: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Select representative weather sampling coordinates within a study area without
    querying every individual raster cell.
    - Area >= 100,000 km2 (national): up to 9 distributed regional cells
    - Area >= 400 km2 (district/regional): up to 5 points (centroid + 4 quadrant extrema)
    - Area < 400 km2 (local watershed): 1 centroid point
    """
    area_km2 = float(study_area.get("areaKm2", 0))
    centroid = study_area.get("centroid") or [12.355, 75.735]
    active_cells = [c for c in (study_area.get("demGrid") or []) if c.get("inside", True)]

    if area_km2 < 400 or len(active_cells) < 4:
        return [{"sample_id": "centroid", "lat": round(float(centroid[0]), 4), "lng": round(float(centroid[1]), 4)}]

    selected: dict[str, dict[str, Any]] = {}

    if area_km2 >= 100_000 and len(active_cells) >= 9:
        # Pick 3x3 quantiles across sorted active cells by row/col
        rows = sorted({c["row"] for c in active_cells})
        cols = sorted({c["col"] for c in active_cells})
        r_picks = [rows[0], rows[len(rows) // 2], rows[-1]]
        c_picks = [cols[0], cols[len(cols) // 2], cols[-1]]
        for ri, r in enumerate(r_picks):
            for ci, c in enumerate(c_picks):
                nearest = min(active_cells, key=lambda cell: abs(cell["row"] - r) + abs(cell["col"] - c))
                sid = f"reg_{ri}_{ci}"
                coord_key = (round(nearest["lat"], 3), round(nearest["lng"], 3))
                if not any((round(v["lat"], 3), round(v["lng"], 3)) == coord_key for v in selected.values()):
                    selected[sid] = {"sample_id": sid, "lat": round(nearest["lat"], 4), "lng": round(nearest["lng"], 4)}
        return list(selected.values())

    # District/regional: centroid + 4 quadrant extrema
    c_lat, c_lng = float(centroid[0]), float(centroid[1])
    selected["centroid"] = {"sample_id": "centroid", "lat": round(c_lat, 4), "lng": round(c_lng, 4)}
    quadrants = {
        "nw": max(active_cells, key=lambda c: c["lat"] - c["lng"]),
        "ne": max(active_cells, key=lambda c: c["lat"] + c["lng"]),
        "sw": min(active_cells, key=lambda c: c["lat"] + c["lng"]),
        "se": min(active_cells, key=lambda c: c["lat"] - c["lng"]),
    }
    for qid, cell in quadrants.items():
        coord_key = (round(cell["lat"], 3), round(cell["lng"], 3))
        if not any((round(v["lat"], 3), round(v["lng"], 3)) == coord_key for v in selected.values()):
            selected[qid] = {"sample_id": qid, "lat": round(cell["lat"], 4), "lng": round(cell["lng"], 4)}
    return list(selected.values())


def compute_data_confidence(
    *,
    age_minutes: Optional[float],
    completeness_ratio: float,
    has_soil_moisture: bool,
    horizon_hours: int,
    model_config: dict[str, Any],
) -> tuple[float, str, bool]:
    """
    Compute transparent data quality & confidence score in [0.05, 1.0].
    Not a statistically calibrated probability of correctness.
    """
    stale_after = float(model_config.get("stale_after_minutes", 180))
    if age_minutes is None:
        age_factor = 0.20
        is_stale = True
    else:
        is_stale = age_minutes > stale_after
        if age_minutes <= 60:
            age_factor = 1.0
        elif age_minutes <= stale_after:
            age_factor = 1.0 - 0.35 * ((age_minutes - 60.0) / max(1.0, stale_after - 60.0))
        else:
            age_factor = max(0.15, 0.65 - 0.001 * (age_minutes - stale_after))

    comp_factor = 0.45 + 0.55 * max(0.0, min(1.0, completeness_ratio))
    soil_factor = 1.0 if has_soil_moisture else 0.85

    if horizon_hours <= 0:
        horizon_factor = 1.0
    elif horizon_hours <= 6:
        horizon_factor = 0.94
    elif horizon_hours <= 12:
        horizon_factor = 0.88
    elif horizon_hours <= 24:
        horizon_factor = 0.80
    else:
        horizon_factor = 0.70

    conf = round(max(0.05, min(1.0, age_factor * comp_factor * soil_factor * horizon_factor)), 3)
    if is_stale or conf < 0.35:
        cat = "Stale / Low"
    elif conf >= 0.75:
        cat = "High"
    elif conf >= 0.50:
        cat = "Moderate"
    else:
        cat = "Low"
    return conf, cat, is_stale


def compute_dynamic_trigger_score(
    *,
    rain_24h: Optional[float],
    rain_72h: Optional[float],
    rain_7d: Optional[float],
    soil_moisture_pct: Optional[float],
    model_config: dict[str, Any],
) -> Optional[float]:
    """
    Compute deterministic dynamic environmental trigger score T(x, t) in [0.0, 1.0].
    Returns None if no rainfall data is available (never silently treats missing as 0).
    """
    if rain_24h is None and rain_72h is None and rain_7d is None:
        return None

    sat = model_config.get("rainfall_saturation_mm") or {"h24": 120.0, "h72": 240.0, "h168": 380.0}
    r24 = rain_24h if rain_24h is not None else 0.0
    r72 = rain_72h if rain_72h is not None else r24
    r168 = rain_7d if rain_7d is not None else r72

    n24 = max(0.0, min(1.0, r24 / max(1.0, float(sat.get("h24", 120.0)))))
    n72 = max(0.0, min(1.0, r72 / max(1.0, float(sat.get("h72", 240.0)))))
    n168 = max(0.0, min(1.0, r168 / max(1.0, float(sat.get("h168", 380.0)))))

    rain_score = 0.50 * n24 + 0.30 * n72 + 0.20 * n168

    if soil_moisture_pct is None:
        return round(max(0.0, min(1.0, rain_score)), 4)

    soil_norm = max(0.0, min(1.0, (float(soil_moisture_pct) - 10.0) / 45.0))
    rw = float(model_config.get("rainfall_weight", 0.65))
    sw = float(model_config.get("soil_moisture_weight", 0.35))
    total_w = (rw + sw) or 1.0
    trigger = (rw * rain_score + sw * soil_norm) / total_w
    return round(max(0.0, min(1.0, trigger)), 4)


def _combine_hazard(static_s: float, trigger_t: float, method: str) -> float:
    if method == "weighted_linear":
        val = 0.55 * static_s + 0.45 * trigger_t
    else:
        # Pure multiplicative H(x,t) = S(x) * T(x,t) so T=0 yields H=0
        val = static_s * trigger_t
    return round(max(0.0, min(1.0, val)), 4)


def _idw_value(lat: float, lng: float, points: list[tuple[float, float, float]]) -> Optional[float]:
    if not points:
        return None
    if len(points) == 1:
        return points[0][2]
    weights = []
    for plat, plng, val in points:
        d2 = (lat - plat) ** 2 + (lng - plng) ** 2
        if d2 < 1e-10:
            return val
        weights.append((1.0 / d2, val))
    w_sum = sum(w for w, _ in weights)
    return sum(w * v for w, v in weights) / w_sum


def compute_dynamic_risk_for_study_area(
    *,
    study_area: dict[str, Any],
    observations: list[dict[str, Any]],
    forecasts: list[dict[str, Any]],
    accumulations: Optional[dict[str, Any]] = None,
    model_config: Optional[dict[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> list[dict[str, Any]]:
    """
    Compute current (horizon=0) and forecast (6h, 12h, 24h, 48h) dynamic risk snapshots
    using multi-point spatial IDW over actual observed and forecast environmental data.
    """
    cfg = model_config or DEFAULT_DYNAMIC_MODEL_CONFIG
    now_dt = now_utc or datetime.now(timezone.utc)
    dem_grid = study_area.get("demGrid") or []
    active_cells = [c for c in dem_grid if c.get("inside", True)]
    if not active_cells or not observations:
        return []

    static_scores = {
        c["id"]: s
        for c in active_cells
        if (s := compute_static_susceptibility_score(c)) is not None
    }
    if not static_scores:
        return []
    static_mean = round(sum(static_scores.values()) / len(static_scores), 4)

    # Group observations & forecasts by sample_id
    obs_by_sample: dict[str, list[dict[str, Any]]] = {}
    for o in observations:
        sid = o.get("sample_id") or "centroid"
        obs_by_sample.setdefault(sid, []).append(o)

    fc_by_sample: dict[str, list[dict[str, Any]]] = {}
    for fc in forecasts or []:
        sid = fc.get("sample_id") or "centroid"
        fc_by_sample.setdefault(sid, []).append(fc)

    thresholds = cfg.get("risk_thresholds") or DEFAULT_DYNAMIC_MODEL_CONFIG["risk_thresholds"]
    method = cfg.get("combination_method", "multiplicative")
    horizons = [0] + list(cfg.get("forecast_horizons_hours") or [6, 12, 24, 48])

    # Precompute per-sample accumulations for h=0
    acc_by_sample: dict[str, dict[str, Any]] = {}
    for sid, s_obs in obs_by_sample.items():
        acc_by_sample[sid] = compute_rainfall_accumulations(
            s_obs,
            ref_time_utc=now_dt,
            windows_hours=cfg.get("rainfall_windows_hours"),
        )

    snapshots: list[dict[str, Any]] = []

    for h in horizons:
        sample_triggers: list[tuple[float, float, float]] = []
        sample_r24s: list[tuple[float, float, float]] = []
        sample_soils: list[tuple[float, float, float]] = []
        sample_summaries: list[dict[str, Any]] = []
        ages: list[float] = []
        comp_ratios: list[float] = []
        sources: set[str] = set()
        valid_times: list[str] = []
        init_times: list[str] = []
        fc_windows: list[float] = []
        r72_vals: list[float] = []
        r7d_vals: list[float] = []

        for sid, s_obs in obs_by_sample.items():
            sorted_obs = sorted((o for o in s_obs if o.get("obs_time_utc")), key=lambda o: o["obs_time_utc"])
            if not sorted_obs:
                continue
            latest_obs = sorted_obs[-1]
            slat, slng = float(latest_obs["lat"]), float(latest_obs["lng"])
            sources.add(latest_obs.get("source", "unknown"))

            try:
                obs_dt = _parse_utc(latest_obs["obs_time_utc"])
                ages.append(round(max(0.0, (now_dt - obs_dt).total_seconds() / 60.0), 1))
            except Exception:
                pass

            s_acc = acc_by_sample[sid]
            comp_ratios.append(float(s_acc.get("completeness_ratio", 0.0)))

            latest_soil = None
            for o in reversed(sorted_obs):
                if o.get("soil_moisture_pct") is not None:
                    latest_soil = float(o["soil_moisture_pct"])
                    break

            if h == 0:
                r24 = s_acc.get("acc_24h_mm")
                r72 = s_acc.get("acc_72h_mm")
                r7d = s_acc.get("acc_7d_mm")
                soil_pct = latest_soil
                valid_times.append(latest_obs["obs_time_utc"])
            else:
                target_dt = now_dt + timedelta(hours=h)
                win24_start = target_dt - timedelta(hours=24)
                s_fcs = fc_by_sample.get(sid) or fc_by_sample.get("centroid") or []

                fc_in_horizon = []
                fc_in_24h = []
                for fc in s_fcs:
                    try:
                        vdt = _parse_utc(fc["valid_time_utc"])
                    except Exception:
                        continue
                    if now_dt < vdt <= target_dt:
                        fc_in_horizon.append((vdt, fc))
                    if win24_start < vdt <= target_dt and vdt > now_dt:
                        fc_in_24h.append((vdt, fc))

                fc_in_horizon.sort(key=lambda item: item[0])
                fc_precips_h = [float(fc["precip_mm"]) for _, fc in fc_in_horizon if fc.get("precip_mm") is not None]
                if not fc_precips_h:
                    continue

                fc_cum_h = round(sum(fc_precips_h), 2)
                fc_windows.append(fc_cum_h)

                # Proper 24h window ending at target_dt: combine observed hours in (target_dt-24h, now_dt] + forecast hours in (now_dt, target_dt]
                fc_24_part = sum(float(fc["precip_mm"]) for _, fc in fc_in_24h if fc.get("precip_mm") is not None)
                obs_24_part = sum(
                    float(o["rainfall_mm"])
                    for o in sorted_obs
                    if o.get("rainfall_mm") is not None and win24_start < _parse_utc(o["obs_time_utc"]) <= now_dt
                )
                r24 = round(obs_24_part + fc_24_part, 2)

                base_72 = s_acc.get("acc_72h_mm")
                base_7d = s_acc.get("acc_7d_mm")
                r72 = round((base_72 if base_72 is not None else 0.0) + fc_cum_h, 2) if (base_72 is not None or fc_cum_h > 0) else None
                r7d = round((base_7d if base_7d is not None else 0.0) + fc_cum_h, 2) if (base_7d is not None or fc_cum_h > 0) else None

                fc_soils = [float(fc["soil_moisture_pct"]) for _, fc in fc_in_horizon if fc.get("soil_moisture_pct") is not None]
                soil_pct = fc_soils[-1] if fc_soils else latest_soil
                valid_times.append(target_dt.isoformat(timespec="seconds"))
                if fc_in_horizon[0][1].get("init_time_utc"):
                    init_times.append(fc_in_horizon[0][1]["init_time_utc"])

            trig = compute_dynamic_trigger_score(
                rain_24h=r24,
                rain_72h=r72,
                rain_7d=r7d,
                soil_moisture_pct=soil_pct,
                model_config=cfg,
            )
            if trig is None:
                continue

            sample_triggers.append((slat, slng, trig))
            if r24 is not None:
                sample_r24s.append((slat, slng, float(r24)))
            if soil_pct is not None:
                sample_soils.append((slat, slng, float(soil_pct)))
            if r72 is not None:
                r72_vals.append(float(r72))
            if r7d is not None:
                r7d_vals.append(float(r7d))
            sample_summaries.append({
                "sampleId": sid,
                "lat": slat,
                "lng": slng,
                "rain24hMm": r24,
                "soilMoisturePct": soil_pct,
                "triggerScore": trig,
            })

        if not sample_triggers:
            continue

        age_minutes = round(max(ages), 1) if ages else None
        completeness = round(sum(comp_ratios) / len(comp_ratios), 3) if comp_ratios else 0.0
        conf, conf_cat, is_stale = compute_data_confidence(
            age_minutes=age_minutes,
            completeness_ratio=completeness,
            has_soil_moisture=len(sample_soils) > 0,
            horizon_hours=h,
            model_config=cfg,
        )

        cell_outputs = []
        hazard_vals = []
        cell_triggers = []
        for cell in active_cells:
            if cell["id"] not in static_scores:
                continue
            s_val = static_scores[cell["id"]]
            c_trig = round(_idw_value(cell["lat"], cell["lng"], sample_triggers) or 0.0, 4)
            c_r24 = _idw_value(cell["lat"], cell["lng"], sample_r24s)
            c_soil = _idw_value(cell["lat"], cell["lng"], sample_soils)
            h_val = _combine_hazard(s_val, c_trig, method)
            r_cls = classify_hazard_score(h_val, thresholds)
            hazard_vals.append(h_val)
            cell_triggers.append(c_trig)
            cell_outputs.append({
                "id": cell["id"],
                "row": cell["row"],
                "col": cell["col"],
                "lat": cell["lat"],
                "lng": cell["lng"],
                "bounds": cell["bounds"],
                "staticScore": s_val,
                "triggerScore": c_trig,
                "hazardScore": h_val,
                "rain24hMm": round(c_r24, 1) if c_r24 is not None else None,
                "soilMoisturePct": round(c_soil, 1) if c_soil is not None else None,
                "riskClass": r_cls,
                "color": RISK_COLORS[r_cls],
            })

        mean_h = sum(hazard_vals) / len(hazard_vals)
        max_h = max(hazard_vals)
        area_hazard = round(max(0.0, min(1.0, 0.52 * mean_h + 0.48 * max_h)), 4)
        area_class = classify_hazard_score(area_hazard, thresholds)
        mean_trig = round(sum(cell_triggers) / len(cell_triggers), 4)

        snapshots.append({
            "study_area_id": study_area["id"],
            "study_area_name": study_area["name"],
            "horizon_hours": h,
            "valid_time_utc": max(valid_times) if valid_times else now_dt.isoformat(timespec="seconds"),
            "init_time_utc": max(init_times) if init_times else None,
            "static_score_mean": static_mean,
            "trigger_score": mean_trig,
            "hazard_score": area_hazard,
            "risk_class": area_class,
            "data_confidence": conf,
            "confidence_category": conf_cat,
            "is_stale": is_stale,
            "data_age_minutes": age_minutes,
            "source_name": ", ".join(sorted(sources)) if sources else "none",
            "model_version": cfg.get("model_version", "1.0.0"),
            "calibrated": bool(cfg.get("calibrated", False)),
            "factors": {
                "rain24hMm": round(sum(v for _, _, v in sample_r24s) / len(sample_r24s), 2) if sample_r24s else None,
                "rain72hMm": round(sum(r72_vals) / len(r72_vals), 2) if r72_vals else None,
                "rain7dMm": round(sum(r7d_vals) / len(r7d_vals), 2) if r7d_vals else None,
                "forecastRainMm": round(sum(fc_windows) / len(fc_windows), 2) if fc_windows else 0.0,
                "soilMoisturePct": round(sum(v for _, _, v in sample_soils) / len(sample_soils), 1) if sample_soils else None,
                "completenessRatio": completeness,
                "spatialSampling": {
                    "mode": "multi_point_idw" if len(sample_summaries) > 1 else "single_point",
                    "sampleCount": len(sample_summaries),
                    "samples": sample_summaries,
                },
            },
            "cells": cell_outputs,
        })

    return snapshots
