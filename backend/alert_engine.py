"""Alert lifecycle engine with hysteresis, deduplication, and resolution."""

from datetime import datetime, timezone
from typing import Any, Optional

from .config import DEFAULT_DYNAMIC_MODEL_CONFIG


STATE_ORDER = {
    "Normal": 0,
    "Resolved": 0,
    "Watch": 1,
    "Warning": 2,
    "Critical": 3,
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AlertEngine:
    """
    Evaluates dynamic risk snapshots to manage application-level alert states
    (Normal -> Watch -> Warning -> Critical -> Resolved) with hysteresis and deduplication.

    Note: These are application-level alerts, not official government disaster warnings.
    """

    def __init__(self, db):
        self.db = db

    def _target_state(self, hazard_score: float, thresholds: dict[str, float]) -> str:
        if hazard_score >= thresholds["very_high"]:
            return "Critical"
        if hazard_score >= thresholds["high"]:
            return "Warning"
        if hazard_score >= thresholds["moderate"]:
            return "Watch"
        return "Normal"

    def evaluate_snapshot(
        self,
        snapshot: dict[str, Any],
        model_config: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        cfg = model_config or DEFAULT_DYNAMIC_MODEL_CONFIG
        thresholds = cfg.get("risk_thresholds") or DEFAULT_DYNAMIC_MODEL_CONFIG["risk_thresholds"]
        hysteresis = float(cfg.get("alert_hysteresis", 0.04))

        area_id = snapshot["study_area_id"]
        horizon = int(snapshot.get("horizon_hours", 0))
        dedup_key = f"{area_id}:h{horizon}"
        hazard_score = float(snapshot["hazard_score"])

        existing = self.db.get_active_alert_by_dedup(dedup_key)
        raw_state = self._target_state(hazard_score, thresholds)

        factors = snapshot.get("factors") or {}
        trigger_factors = {
            "hazardScore": hazard_score,
            "triggerScore": snapshot["trigger_score"],
            "staticScoreMean": snapshot["static_score_mean"],
            "rain24hMm": factors.get("rain24hMm"),
            "rain72hMm": factors.get("rain72hMm"),
            "forecastRainMm": factors.get("forecastRainMm"),
            "soilMoisturePct": factors.get("soilMoisturePct"),
            "isForecast": horizon > 0,
            "horizonHours": horizon,
            "calibrated": bool(snapshot.get("calibrated", False)),
        }

        if not existing:
            if raw_state == "Normal":
                return None
            return self.db.upsert_alert_event({
                "study_area_id": area_id,
                "study_area_name": snapshot["study_area_name"],
                "horizon_hours": horizon,
                "dedup_key": dedup_key,
                "state": raw_state,
                "previous_state": "Normal",
                "hazard_score": hazard_score,
                "rain_24h_mm": factors.get("rain24hMm"),
                "rain_72h_mm": factors.get("rain72hMm"),
                "forecast_rain_mm": factors.get("forecastRainMm"),
                "data_confidence": snapshot["data_confidence"],
                "trigger_factors": trigger_factors,
                "source_timestamp_utc": snapshot["valid_time_utc"],
                "model_version": snapshot["model_version"],
            })

        prev_state = existing["state"]
        prev_rank = STATE_ORDER.get(prev_state, 0)
        new_rank = STATE_ORDER.get(raw_state, 0)

        # Apply hysteresis on downgrades to prevent alert flapping
        effective_state = raw_state
        if new_rank < prev_rank:
            if prev_state == "Critical" and hazard_score >= (thresholds["very_high"] - hysteresis):
                effective_state = "Critical"
            elif prev_state == "Warning" and hazard_score >= (thresholds["high"] - hysteresis):
                effective_state = "Warning"
            elif prev_state == "Watch" and hazard_score >= (thresholds["moderate"] - hysteresis):
                effective_state = "Watch"

        if effective_state == "Normal":
            return self.db.upsert_alert_event({
                "id": existing["id"],
                "study_area_id": area_id,
                "study_area_name": snapshot["study_area_name"],
                "horizon_hours": horizon,
                "dedup_key": dedup_key,
                "state": "Resolved",
                "previous_state": prev_state,
                "hazard_score": hazard_score,
                "rain_24h_mm": factors.get("rain24hMm"),
                "rain_72h_mm": factors.get("rain72hMm"),
                "forecast_rain_mm": factors.get("forecastRainMm"),
                "data_confidence": snapshot["data_confidence"],
                "trigger_factors": trigger_factors,
                "source_timestamp_utc": snapshot["valid_time_utc"],
                "model_version": snapshot["model_version"],
                "resolved_at": _utc_now(),
            })

        score_delta = abs(hazard_score - float(existing["hazardScore"]))
        if effective_state == prev_state and score_delta < 0.05:
            # Deduplicate: no meaningful state or score change
            return existing

        return self.db.upsert_alert_event({
            "id": existing["id"],
            "study_area_id": area_id,
            "study_area_name": snapshot["study_area_name"],
            "horizon_hours": horizon,
            "dedup_key": dedup_key,
            "state": effective_state,
            "previous_state": prev_state,
            "hazard_score": hazard_score,
            "rain_24h_mm": factors.get("rain24hMm"),
            "rain_72h_mm": factors.get("rain72hMm"),
            "forecast_rain_mm": factors.get("forecastRainMm"),
            "data_confidence": snapshot["data_confidence"],
            "trigger_factors": trigger_factors,
            "source_timestamp_utc": snapshot["valid_time_utc"],
            "model_version": snapshot["model_version"],
        })
