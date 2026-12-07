"""Rainfall accumulation, antecedent rainfall, and threshold evaluation engine."""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .config import DEFAULT_RAINFALL_THRESHOLDS


def _parse_utc(ts: str) -> datetime:
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_rainfall_accumulations(
    observations: list[dict[str, Any]],
    ref_time_utc: Optional[datetime] = None,
    windows_hours: Optional[list[int]] = None,
) -> dict[str, Any]:
    """
    Compute rolling rainfall accumulations and antecedent totals from UTC observations.

    - Deduplicates observations by obs_time_utc (retaining latest retrieved_at_utc).
    - Handles out-of-order timestamps.
    - Never silently converts missing periods to zero: if a window has no valid
      observations, its accumulation is None and completeness_ratio is reduced.
    """
    windows = windows_hours or [1, 3, 6, 12, 24, 48, 72, 168, 360]

    # Deduplicate by obs_time_utc keeping latest retrieval timestamp
    dedup: dict[datetime, dict[str, Any]] = {}
    for obs in observations or []:
        raw_ts = obs.get("obs_time_utc")
        if not raw_ts:
            continue
        try:
            dt = _parse_utc(raw_ts)
        except Exception:
            continue
        prev = dedup.get(dt)
        if prev is None or str(obs.get("retrieved_at_utc", "")) >= str(prev.get("retrieved_at_utc", "")):
            dedup[dt] = obs

    sorted_items = sorted(dedup.items(), key=lambda kv: kv[0])
    if ref_time_utc is not None:
        ref_dt = ref_time_utc.astimezone(timezone.utc) if ref_time_utc.tzinfo else ref_time_utc.replace(tzinfo=timezone.utc)
    elif sorted_items:
        ref_dt = sorted_items[-1][0]
    else:
        ref_dt = datetime.now(timezone.utc)

    source = sorted_items[-1][1].get("source", "unknown") if sorted_items else "none"

    def _window_stats(hours: int) -> tuple[Optional[float], int]:
        start_dt = ref_dt - timedelta(hours=hours)
        vals = []
        for dt, obs in sorted_items:
            if start_dt < dt <= ref_dt:
                r = obs.get("rainfall_mm")
                if r is not None:
                    vals.append(float(r))
        if not vals:
            return None, 0
        return round(sum(vals), 2), len(vals)

    win_map: dict[int, Optional[float]] = {}
    win_counts: dict[int, int] = {}
    for h in windows:
        total, cnt = _window_stats(h)
        win_map[h] = total
        win_counts[h] = cnt

    # Peak hourly intensity in last 24h
    start_24 = ref_dt - timedelta(hours=24)
    vals_24 = [
        float(obs["rainfall_mm"])
        for dt, obs in sorted_items
        if start_24 < dt <= ref_dt and obs.get("rainfall_mm") is not None
    ]
    peak_intensity = round(max(vals_24), 2) if vals_24 else None

    # Completeness evaluated over 72h primary trigger window
    expected_72 = 72.0
    valid_72 = win_counts.get(72, 0)
    completeness_ratio = round(min(1.0, valid_72 / expected_72), 3)
    is_complete = completeness_ratio >= 0.80

    return {
        "computed_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ref_time_utc": ref_dt.isoformat(timespec="seconds"),
        "source": source,
        "acc_1h_mm": win_map.get(1),
        "acc_3h_mm": win_map.get(3),
        "acc_6h_mm": win_map.get(6),
        "acc_12h_mm": win_map.get(12),
        "acc_24h_mm": win_map.get(24),
        "acc_48h_mm": win_map.get(48),
        "acc_72h_mm": win_map.get(72),
        "acc_7d_mm": win_map.get(168),
        "acc_15d_mm": win_map.get(360),
        "peak_intensity_mmh": peak_intensity,
        "completeness_ratio": completeness_ratio,
        "is_complete": is_complete,
    }


def evaluate_rainfall_thresholds(
    accumulations: Optional[dict[str, Any]],
    region_name: str = "",
    thresholds: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """
    Evaluate Intensity-Duration (I = a * D^(-b)) and rolling accumulation thresholds.

    Explicitly marks uncalibrated experimental thresholds as calibrated=False.
    """
    th_list = thresholds or DEFAULT_RAINFALL_THRESHOLDS
    if not accumulations:
        return {
            "evaluated": False,
            "exceeded": False,
            "calibrated": False,
            "note": "No rainfall accumulation data available.",
            "checks": [],
        }

    # Pick region-appropriate experimental ID curve
    r_low = (region_name or "").lower()
    if any(k in r_low for k in ("joshimath", "himachal", "sikkim", "darjeeling", "himalaya", "chamoli", "ramban")):
        id_cfg = next((t for t in th_list if "Himalaya" in t["region"]), th_list[0])
    else:
        id_cfg = next((t for t in th_list if "Western Ghats" in t["region"]), th_list[0])

    roll_cfg = next((t for t in th_list if t["threshold_type"] == "rolling_accumulation"), th_list[-1])

    a = float(id_cfg["parameters"]["a"])
    b = float(id_cfg["parameters"]["b"])

    checks = []
    any_exceeded = False

    for dur_h, key in [(1, "acc_1h_mm"), (3, "acc_3h_mm"), (6, "acc_6h_mm"), (12, "acc_12h_mm"), (24, "acc_24h_mm"), (48, "acc_48h_mm"), (72, "acc_72h_mm")]:
        acc_val = accumulations.get(key)
        if acc_val is None:
            continue
        obs_intensity = round(acc_val / dur_h, 2)
        thresh_intensity = round(a * (dur_h ** (-b)), 2)
        exceeded = obs_intensity >= thresh_intensity
        if exceeded:
            any_exceeded = True
        checks.append({
            "type": "intensity_duration",
            "duration_hours": dur_h,
            "observed_intensity_mmh": obs_intensity,
            "threshold_intensity_mmh": thresh_intensity,
            "exceeded": exceeded,
            "calibrated": id_cfg.get("calibrated", False),
            "source": id_cfg.get("region"),
        })

    r24 = accumulations.get("acc_24h_mm")
    r72 = accumulations.get("acc_72h_mm")
    r7d = accumulations.get("acc_7d_mm")
    rp = roll_cfg["parameters"]
    for label, val, limit in [
        ("24h Rolling", r24, rp["rain_24h_mm"]),
        ("72h Rolling", r72, rp["rain_72h_mm"]),
        ("7d Antecedent", r7d, rp["antecedent_7d_mm"]),
    ]:
        if val is None:
            continue
        exceeded = val >= limit
        if exceeded:
            any_exceeded = True
        checks.append({
            "type": "rolling_accumulation",
            "window": label,
            "observed_mm": val,
            "threshold_mm": limit,
            "exceeded": exceeded,
            "calibrated": roll_cfg.get("calibrated", False),
            "source": roll_cfg.get("region"),
        })

    return {
        "evaluated": True,
        "exceeded": any_exceeded,
        "calibrated": False,
        "note": "Experimental uncalibrated thresholds — for situational awareness only.",
        "checks": checks,
    }
