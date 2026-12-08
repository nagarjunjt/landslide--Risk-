"""Gemini AI Landslide Risk Assistant with validated function calling & map actions."""

import json
import logging
import math
import re
import threading
import time
from typing import Any, Callable, Optional

from .config import get_gemini_api_key, get_gemini_model
from .data_registry import build_data_source_registry, compute_uncertainty_and_sensitivity
from .exposure_engine import compute_exposure_summary
from .raster_gis import analyze_polygon_risk, compute_risk_zone_areas
from .validation_engine import run_landslide_validation

logger = logging.getLogger("georisk.ai")

ALLOWED_MAP_ACTIONS = {
    "fly_to_location",
    "select_study_area",
    "select_risk_cell",
    "set_forecast_horizon",
    "set_map_layer",
    "highlight_returned_cells",
    "compare_snapshots",
}

ALLOWED_MAP_LAYERS = {"static", "dynamic", "rainfall", "soil"}
ALLOWED_HORIZONS = {0, 6, 12, 24, 48}

SYSTEM_INSTRUCTION = """You are the GeoRisk Landslide Risk Assistant for India.
You help civil engineers and analysts understand landslide susceptibility, dynamic hazard H(x,t), rainfall accumulations, forecast horizons, risk-zone areas, validation status, and data quality.

STRICT SCIENTIFIC & OPERATIONAL RULES:
1. ALWAYS call the provided backend tools to retrieve actual study-area, snapshot, rainfall, cell, risk-zone area, validation, uncertainty, and data-registry data before answering.
2. NEVER invent risk scores, rainfall values, coordinates, risk classes, affected areas (km2 or ha), landslide counts, AUC/F1 values, or data confidence.
3. If a tool returns that data or validation is unavailable (e.g., insufficient verified landslide inventory), explicitly state that it is unavailable.
4. Clearly distinguish Static Susceptibility S(x) from Dynamic Hazard H(x,t), Hypothetical Scenarios, and Rainfall Threshold status.
5. Identify provenance in your answers when summarizing risk: Study Area, Model Version, Data Timestamp, Data Sources (Observed/Derived/Modelled/Proxy), Validation Status, and Key Limitations.
6. NEVER claim that H(x,t) is a calibrated probability or that the system is suitable for public safety warnings.
7. When the user asks to navigate, focus on a cell, switch forecast horizon, change map layer, or compare snapshots, call `request_map_action` with validated arguments."""


class SlidingWindowRateLimiter:
    def __init__(self, max_calls: int = 20, window_sec: float = 60.0):
        self.max_calls = max_calls
        self.window_sec = window_sec
        self._calls: list[float] = []
        self._lock = threading.Lock()

    def allow(self) -> bool:
        now = time.monotonic()
        with self._lock:
            self._calls = [t for t in self._calls if (now - t) < self.window_sec]
            if len(self._calls) >= self.max_calls:
                return False
            self._calls.append(now)
            return True


def validate_map_action(action_type: str, params: dict[str, Any]) -> dict[str, Any]:
    """Strictly validate map actions before returning them to the frontend."""
    if action_type not in ALLOWED_MAP_ACTIONS:
        raise ValueError(f"Unauthorized or unsupported map action: {action_type}")
    if not isinstance(params, dict):
        raise ValueError("Map action params must be an object.")

    clean: dict[str, Any] = {}
    if action_type == "fly_to_location":
        lat = float(params["lat"])
        lng = float(params["lng"])
        height_m = float(params.get("heightMeters", 45000))
        if not (math.isfinite(lat) and math.isfinite(lng) and math.isfinite(height_m)):
            raise ValueError("Coordinates must be finite numbers.")
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            raise ValueError("Coordinates out of range.")
        clean = {"lat": lat, "lng": lng, "heightMeters": max(500.0, min(20_000_000.0, height_m))}
    elif action_type == "select_study_area":
        area_id = str(params["studyAreaId"]).strip()
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", area_id):
            raise ValueError("Invalid studyAreaId.")
        clean = {"studyAreaId": area_id}
    elif action_type == "select_risk_cell":
        cell_id = int(params["cellId"])
        if cell_id < 0 or cell_id > 500:
            raise ValueError("Invalid cellId.")
        clean = {"cellId": cell_id}
    elif action_type == "set_forecast_horizon":
        h = int(params["horizonHours"])
        if h not in ALLOWED_HORIZONS:
            raise ValueError(f"Unsupported horizonHours: {h}")
        clean = {"horizonHours": h}
    elif action_type == "set_map_layer":
        layer = str(params["layer"]).strip()
        if layer not in ALLOWED_MAP_LAYERS:
            raise ValueError(f"Unsupported map layer: {layer}")
        clean = {"layer": layer}
    elif action_type == "highlight_returned_cells":
        raw_ids = params.get("cellIds") or []
        if not isinstance(raw_ids, list):
            raise ValueError("cellIds must be a list.")
        clean = {"cellIds": [int(x) for x in raw_ids[:25] if 0 <= int(x) <= 500]}
    elif action_type == "compare_snapshots":
        b = int(params.get("baseHorizon", 0))
        c = int(params.get("compareHorizon", 24))
        if b not in ALLOWED_HORIZONS or c not in ALLOWED_HORIZONS:
            raise ValueError("Invalid comparison horizon.")
        clean = {"baseHorizon": b, "compareHorizon": c}

    return {"type": action_type, "params": clean}


class GeminiAssistantService:
    """Backend-only Gemini AI assistant with tool calling and strict validation."""

    def __init__(self, db, client_factory: Optional[Callable[[str], Any]] = None):
        self.db = db
        self._client_factory = client_factory
        self._rate_limiter = SlidingWindowRateLimiter(max_calls=20, window_sec=60.0)

    def _get_client(self):
        api_key = get_gemini_api_key()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured on the backend.")
        if self._client_factory:
            return self._client_factory(api_key)
        from google import genai
        from google.genai import types

        return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=25_000))

    def _resolve_area(self, study_area_id: Optional[str]) -> dict[str, Any]:
        cfg = self.db.get_config()
        aid = study_area_id or cfg.get("activeStudyAreaId") or "kodagu"
        area = self.db.get_study_area(aid)
        if not area:
            raise ValueError(f"Study area '{aid}' not found.")
        return area

    # ---------------- Validated Tool Implementations ----------------

    def tool_get_study_area_summary(self, study_area_id: Optional[str] = None) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        inv = self.db.list_inventory(area["id"])
        return {
            "id": area["id"],
            "name": area["name"],
            "source": area["source"],
            "areaKm2": area["areaKm2"],
            "centroid": area["centroid"],
            "bbox": area["bbox"],
            "demLive": area["demLive"],
            "demStats": area["demStats"],
            "inventoryCount": len(inv),
            "isCoarseNationalOverview": area["id"] == "india",
        }

    def tool_get_risk_snapshot(self, study_area_id: Optional[str] = None, horizon_hours: int = 0) -> dict[str, Any]:
        h = int(horizon_hours)
        if h not in ALLOWED_HORIZONS:
            raise ValueError(f"horizon_hours must be one of {sorted(ALLOWED_HORIZONS)}")
        area = self._resolve_area(study_area_id)
        snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=h)
        if not snap:
            return {"available": False, "studyAreaId": area["id"], "horizonHours": h, "message": "No dynamic snapshot available."}
        return {
            "available": True,
            "studyAreaId": snap["studyAreaId"],
            "studyAreaName": snap["studyAreaName"],
            "horizonHours": snap["horizonHours"],
            "validTimeUtc": snap["validTimeUtc"],
            "staticScoreMean": snap["staticScoreMean"],
            "triggerScore": snap["triggerScore"],
            "hazardScore": snap["hazardScore"],
            "riskClass": snap["riskClass"],
            "dataConfidence": snap["dataConfidence"],
            "confidenceCategory": snap["confidenceCategory"],
            "isStale": snap["isStale"],
            "sourceName": snap["sourceName"],
            "modelVersion": snap["modelVersion"],
            "calibrated": False,
            "factors": snap["factors"],
        }

    def tool_get_risk_forecast(self, study_area_id: Optional[str] = None) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        out = {}
        for h in (6, 12, 24, 48):
            snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=h)
            if snap:
                out[f"+{h}h"] = {
                    "horizonHours": h,
                    "validTimeUtc": snap["validTimeUtc"],
                    "hazardScore": snap["hazardScore"],
                    "riskClass": snap["riskClass"],
                    "triggerScore": snap["triggerScore"],
                    "dataConfidence": snap["dataConfidence"],
                    "forecastRainMm": snap["factors"].get("forecastRainMm"),
                }
        return {"studyAreaId": area["id"], "available": len(out) > 0, "forecasts": out}

    def tool_get_highest_risk_cells(
        self, study_area_id: Optional[str] = None, horizon_hours: int = 0, limit: int = 5
    ) -> dict[str, Any]:
        h = int(horizon_hours)
        lim = max(1, min(15, int(limit)))
        if h not in ALLOWED_HORIZONS:
            raise ValueError("Invalid horizon_hours")
        area = self._resolve_area(study_area_id)
        snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=h)
        if not snap:
            return {"available": False, "studyAreaId": area["id"], "cells": []}
        top = sorted(snap.get("cells") or [], key=lambda c: c["hazardScore"], reverse=True)[:lim]
        return {"available": True, "studyAreaId": area["id"], "horizonHours": h, "cells": top}

    def tool_get_rainfall_summary(self, study_area_id: Optional[str] = None) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        acc = self.db.get_latest_rainfall_accumulation(area["id"])
        if not acc:
            return {"available": False, "studyAreaId": area["id"], "message": "No rainfall accumulation available."}
        return {"available": True, "studyAreaId": area["id"], "accumulations": acc}

    def tool_compare_risk_snapshots(
        self, study_area_id: Optional[str] = None, base_horizon: int = 0, compare_horizon: int = 24
    ) -> dict[str, Any]:
        b = int(base_horizon)
        c = int(compare_horizon)
        if b not in ALLOWED_HORIZONS or c not in ALLOWED_HORIZONS:
            raise ValueError("Invalid horizon for comparison.")
        area = self._resolve_area(study_area_id)
        s1 = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=b)
        s2 = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=c)
        if not s1 or not s2:
            return {"available": False, "studyAreaId": area["id"], "message": "One or both snapshots are unavailable."}
        delta = round(s2["hazardScore"] - s1["hazardScore"], 4)
        return {
            "available": True,
            "studyAreaId": area["id"],
            "baseHorizon": b,
            "compareHorizon": c,
            "baseHazardScore": s1["hazardScore"],
            "baseRiskClass": s1["riskClass"],
            "compareHazardScore": s2["hazardScore"],
            "compareRiskClass": s2["riskClass"],
            "hazardDelta": delta,
            "trend": "increasing" if delta > 0.02 else ("decreasing" if delta < -0.02 else "stable"),
        }

    def tool_get_cell_details(
        self, cell_id: int, study_area_id: Optional[str] = None, horizon_hours: int = 0
    ) -> dict[str, Any]:
        cid = int(cell_id)
        if cid < 0 or cid > 500:
            raise ValueError("cell_id out of range.")
        h = int(horizon_hours)
        if h not in ALLOWED_HORIZONS:
            raise ValueError("Invalid horizon_hours.")
        area = self._resolve_area(study_area_id)
        static_cell = next((c for c in (area.get("demGrid") or []) if c["id"] == cid), None)
        if not static_cell:
            return {"available": False, "message": f"Cell {cid} not found in {area['id']}."}
        snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=h)
        dyn_cell = next((c for c in (snap.get("cells") or []) if c["id"] == cid), None) if snap else None
        return {
            "available": True,
            "studyAreaId": area["id"],
            "horizonHours": h,
            "static": static_cell,
            "dynamic": dyn_cell,
        }

    def tool_get_data_quality_summary(self, study_area_id: Optional[str] = None) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=0)
        sources = self.db.list_data_source_status()
        return {
            "studyAreaId": area["id"],
            "snapshotAvailable": snap is not None,
            "dataConfidence": snap["dataConfidence"] if snap else None,
            "confidenceCategory": snap["confidenceCategory"] if snap else "Unavailable",
            "isStale": snap["isStale"] if snap else True,
            "dataAgeMinutes": snap["dataAgeMinutes"] if snap else None,
            "validTimeUtc": snap["validTimeUtc"] if snap else None,
            "providers": sources,
            "calibrated": False,
        }

    def tool_get_ahp_model_summary(self) -> dict[str, Any]:
        return self.db.get_active_ahp_model_config()

    def tool_get_exposure_summary(
        self,
        study_area_id: Optional[str] = None,
        mode: str = "dynamic",
        horizon_hours: int = 0,
    ) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        m = "static" if str(mode).lower() == "static" else "dynamic"
        snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=int(horizon_hours)) if m == "dynamic" else None
        cached = self.db.get_exposure_features(area["id"])
        features = (cached or {}).get("features") or []
        source_label = (cached or {}).get("source") or "OpenStreetMap Overpass API"
        res = compute_exposure_summary(area, features, source_label=source_label, dynamic_snapshot=snap, mode=m)
        res["studyAreaId"] = area["id"]
        res["studyAreaName"] = area["name"]
        return res

    def tool_get_data_source_registry(self, study_area_id: Optional[str] = None) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=0)
        inv = self.db.list_inventory(area["id"])
        return {
            "studyAreaId": area["id"],
            "studyAreaName": area["name"],
            "registry": build_data_source_registry(area, snap, inv),
        }

    def tool_get_risk_zone_areas(
        self,
        study_area_id: Optional[str] = None,
        mode: str = "dynamic",
        horizon_hours: int = 0,
    ) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        m = "static" if str(mode).lower() == "static" else "dynamic"
        snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=int(horizon_hours)) if m == "dynamic" else None
        if m == "dynamic" and snap is None:
            return {"available": False, "studyAreaId": area["id"], "message": "No dynamic snapshot available; run live refresh or request mode='static'."}
        res = compute_risk_zone_areas(area, snap, mode=m)
        res["studyAreaId"] = area["id"]
        res["studyAreaName"] = area["name"]
        res["horizonHours"] = int(horizon_hours) if m == "dynamic" else None
        return res

    def tool_get_validation_metrics(self, study_area_id: Optional[str] = None) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        inv = self.db.list_inventory(area["id"])
        val = run_landslide_validation(area.get("demGrid") or [], inv, score_key="susceptibilityScore")
        val["studyAreaId"] = area["id"]
        val["studyAreaName"] = area["name"]
        return val

    def tool_get_model_uncertainty(self, study_area_id: Optional[str] = None) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        ahp_cfg = self.db.get_active_ahp_model_config()
        snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=0)
        inv = self.db.list_inventory(area["id"])
        val = run_landslide_validation(area.get("demGrid") or [], inv, score_key="susceptibilityScore")
        unc = compute_uncertainty_and_sensitivity(area, ahp_cfg, val, snap)
        unc["studyAreaId"] = area["id"]
        unc["studyAreaName"] = area["name"]
        return unc

    def tool_compare_study_areas(self, study_area_a: str, study_area_b: str) -> dict[str, Any]:
        a = self._resolve_area(study_area_a)
        b = self._resolve_area(study_area_b)
        snap_a = self.db.get_latest_dynamic_risk(a["id"], horizon_hours=0)
        snap_b = self.db.get_latest_dynamic_risk(b["id"], horizon_hours=0)
        areas_a = compute_risk_zone_areas(a, snap_a, mode="dynamic" if snap_a else "static")
        areas_b = compute_risk_zone_areas(b, snap_b, mode="dynamic" if snap_b else "static")
        return {
            "areaA": {
                "id": a["id"],
                "name": a["name"],
                "totalAreaKm2": areas_a["totalAreaKm2"],
                "highAndVeryHighKm2": areas_a["highAndVeryHighKm2"],
                "highAndVeryHighPct": areas_a["highAndVeryHighPct"],
                "hazardScore": snap_a["hazardScore"] if snap_a else None,
                "riskClass": snap_a["riskClass"] if snap_a else None,
            },
            "areaB": {
                "id": b["id"],
                "name": b["name"],
                "totalAreaKm2": areas_b["totalAreaKm2"],
                "highAndVeryHighKm2": areas_b["highAndVeryHighKm2"],
                "highAndVeryHighPct": areas_b["highAndVeryHighPct"],
                "hazardScore": snap_b["hazardScore"] if snap_b else None,
                "riskClass": snap_b["riskClass"] if snap_b else None,
            },
        }

    def tool_find_high_risk_zones(self, study_area_id: Optional[str] = None, horizon_hours: int = 0) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=int(horizon_hours))
        areas = compute_risk_zone_areas(area, snap, mode="dynamic" if snap else "static")
        top_cells = self.tool_get_highest_risk_cells(area["id"], horizon_hours=int(horizon_hours), limit=5) if snap else {"cells": []}
        return {
            "studyAreaId": area["id"],
            "highAndVeryHighKm2": areas["highAndVeryHighKm2"],
            "highAndVeryHighHa": areas["highAndVeryHighHa"],
            "highAndVeryHighPct": areas["highAndVeryHighPct"],
            "highZone": areas["zones"].get("High"),
            "veryHighZone": areas["zones"].get("Very High"),
            "topCells": top_cells.get("cells", []),
        }

    def tool_analyze_polygon_risk(self, polygon_geojson: dict[str, Any], study_area_id: Optional[str] = None) -> dict[str, Any]:
        area = self._resolve_area(study_area_id)
        snap = self.db.get_latest_dynamic_risk(area["id"], horizon_hours=0)
        res = analyze_polygon_risk(polygon_geojson, area, snap)
        res["studyAreaId"] = area["id"]
        return res

    def tool_explain_cell_score(
        self,
        cell_id: int,
        study_area_id: Optional[str] = None,
        horizon_hours: int = 0,
    ) -> dict[str, Any]:
        details = self.tool_get_cell_details(cell_id, study_area_id, horizon_hours)
        if not details.get("available"):
            return details
        st = details.get("static") or {}
        dyn = details.get("dynamic") or {}
        ahp_cfg = self.db.get_active_ahp_model_config()
        weights = ahp_cfg.get("weights") or {}
        scores = st.get("criterionScores") or {}
        contributions = {
            k: round(float(weights.get(k, 0.0)) * float(scores[k]), 4)
            for k in scores
            if scores.get(k) is not None
        }
        return {
            "studyAreaId": details["studyAreaId"],
            "cellId": int(cell_id),
            "modelVersion": ahp_cfg.get("modelVersion"),
            "susceptibilityScore": st.get("susceptibilityScore"),
            "susceptibilityClass": st.get("susceptibilityClass"),
            "criterionScores": scores,
            "criterionWeights": weights,
            "weightedContributions": contributions,
            "dynamicHazardScore": dyn.get("hazardScore"),
            "dynamicRiskClass": dyn.get("riskClass"),
            "triggerScore": dyn.get("triggerScore"),
            "rain24hMm": dyn.get("rain24hMm"),
            "soilMoisturePct": dyn.get("soilMoisturePct"),
            "terrain": {
                "elevM": st.get("elevM") or st.get("elev"),
                "slopeDeg": st.get("slope"),
                "aspectDeg": st.get("aspectDeg"),
                "twi": st.get("twi"),
                "tri": st.get("tri"),
            },
        }

    def _size_limit_result(self, result: dict[str, Any], max_bytes: int = 16384) -> dict[str, Any]:
        encoded = json.dumps(result)
        if len(encoded.encode("utf-8")) <= max_bytes:
            return result
        trimmed = dict(result)
        if "cells" in trimmed and isinstance(trimmed["cells"], list):
            trimmed["cells"] = trimmed["cells"][:5]
            trimmed["truncated"] = True
        return trimmed

    def execute_tool(self, name: str, args: dict[str, Any], collected_actions: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(args, dict):
            raise ValueError("Tool arguments must be a dictionary.")
        if name == "get_study_area_summary":
            return self._size_limit_result(self.tool_get_study_area_summary(args.get("study_area_id")))
        if name == "get_risk_snapshot":
            return self._size_limit_result(self.tool_get_risk_snapshot(args.get("study_area_id"), args.get("horizon_hours", 0)))
        if name == "get_risk_forecast":
            return self._size_limit_result(self.tool_get_risk_forecast(args.get("study_area_id")))
        if name == "get_highest_risk_cells":
            return self._size_limit_result(self.tool_get_highest_risk_cells(
                args.get("study_area_id"), args.get("horizon_hours", 0), args.get("limit", 5)
            ))
        if name == "get_rainfall_summary":
            return self._size_limit_result(self.tool_get_rainfall_summary(args.get("study_area_id")))
        if name == "compare_risk_snapshots":
            return self._size_limit_result(self.tool_compare_risk_snapshots(
                args.get("study_area_id"), args.get("base_horizon", 0), args.get("compare_horizon", 24)
            ))
        if name == "get_cell_details":
            if "cell_id" not in args:
                raise ValueError("Missing required argument: cell_id")
            return self._size_limit_result(self.tool_get_cell_details(
                args["cell_id"], args.get("study_area_id"), args.get("horizon_hours", 0)
            ))
        if name == "get_data_quality_summary":
            return self._size_limit_result(self.tool_get_data_quality_summary(args.get("study_area_id")))
        if name == "get_ahp_model_summary":
            return self._size_limit_result(self.tool_get_ahp_model_summary())
        if name == "get_exposure_summary":
            return self._size_limit_result(self.tool_get_exposure_summary(
                args.get("study_area_id"), args.get("mode", "dynamic"), args.get("horizon_hours", 0)
            ))
        if name == "get_data_source_registry":
            return self._size_limit_result(self.tool_get_data_source_registry(args.get("study_area_id")))
        if name == "get_risk_zone_areas":
            return self._size_limit_result(self.tool_get_risk_zone_areas(
                args.get("study_area_id"), args.get("mode", "dynamic"), args.get("horizon_hours", 0)
            ))
        if name == "get_validation_metrics":
            return self._size_limit_result(self.tool_get_validation_metrics(args.get("study_area_id")))
        if name == "get_model_uncertainty":
            return self._size_limit_result(self.tool_get_model_uncertainty(args.get("study_area_id")))
        if name == "compare_study_areas":
            return self._size_limit_result(self.tool_compare_study_areas(
                str(args.get("study_area_a", "")), str(args.get("study_area_b", ""))
            ))
        if name == "find_high_risk_zones":
            return self._size_limit_result(self.tool_find_high_risk_zones(
                args.get("study_area_id"), args.get("horizon_hours", 0)
            ))
        if name == "analyze_polygon_risk":
            return self._size_limit_result(self.tool_analyze_polygon_risk(
                args.get("polygon_geojson") or {}, args.get("study_area_id")
            ))
        if name == "explain_cell_score":
            if "cell_id" not in args:
                raise ValueError("Missing required argument: cell_id")
            return self._size_limit_result(self.tool_explain_cell_score(
                args["cell_id"], args.get("study_area_id"), args.get("horizon_hours", 0)
            ))
        if name == "request_map_action":
            action = validate_map_action(str(args.get("action_type", "")), args.get("params") or {})
            collected_actions.append(action)
            return {"accepted": True, "action": action}
        raise ValueError(f"Unknown tool: {name}")

    def chat(
        self,
        message: str,
        study_area_id: Optional[str] = None,
        horizon_hours: int = 0,
        selected_cell_id: Optional[int] = None,
    ) -> dict[str, Any]:
        if not self._rate_limiter.allow():
            raise PermissionError("Assistant rate limit exceeded. Please wait a moment and retry.")

        client = self._get_client()
        model = get_gemini_model()

        from google.genai import types

        # Define clean function declarations for Gemini
        tool_decls = [
            types.FunctionDeclaration(
                name="get_study_area_summary",
                description="Get metadata, area km2, DEM stats, and inventory count for a study area.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={"study_area_id": types.Schema(type="STRING", description="Study area ID (optional, defaults to active)")},
                ),
            ),
            types.FunctionDeclaration(
                name="get_risk_snapshot",
                description="Get current (horizon_hours=0) or forecast dynamic risk snapshot for a study area.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "study_area_id": types.Schema(type="STRING"),
                        "horizon_hours": types.Schema(type="INTEGER", description="0, 6, 12, 24, or 48"),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="get_risk_forecast",
                description="Get all available forecast horizons (+6h, +12h, +24h, +48h) for a study area.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={"study_area_id": types.Schema(type="STRING")},
                ),
            ),
            types.FunctionDeclaration(
                name="get_highest_risk_cells",
                description="Get the highest dynamic hazard cells in the active or specified study area.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "study_area_id": types.Schema(type="STRING"),
                        "horizon_hours": types.Schema(type="INTEGER"),
                        "limit": types.Schema(type="INTEGER"),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="get_rainfall_summary",
                description="Get rolling UTC rainfall accumulations (1h..15d) and completeness ratio.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={"study_area_id": types.Schema(type="STRING")},
                ),
            ),
            types.FunctionDeclaration(
                name="compare_risk_snapshots",
                description="Compare dynamic hazard between two horizons (e.g., 0 vs 24).",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "study_area_id": types.Schema(type="STRING"),
                        "base_horizon": types.Schema(type="INTEGER"),
                        "compare_horizon": types.Schema(type="INTEGER"),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="get_cell_details",
                description="Get static susceptibility and dynamic hazard details for a specific grid cell ID.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "cell_id": types.Schema(type="INTEGER"),
                        "study_area_id": types.Schema(type="STRING"),
                        "horizon_hours": types.Schema(type="INTEGER"),
                    },
                    required=["cell_id"],
                ),
            ),
            types.FunctionDeclaration(
                name="get_data_quality_summary",
                description="Get data confidence, staleness, observation age, and provider status.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={"study_area_id": types.Schema(type="STRING")},
                ),
            ),
            types.FunctionDeclaration(
                name="get_ahp_model_summary",
                description="Get active AHP criteria, pairwise matrix, eigenvector weights, CI, CR, Weighted Overlay method, and model version.",
                parameters=types.Schema(type="OBJECT", properties={}),
            ),
            types.FunctionDeclaration(
                name="get_exposure_summary",
                description="Get infrastructure & population exposure inside landslide risk zones (road km, settlements/villages, hospitals/schools) from cached OSM or uploaded GeoJSON.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "study_area_id": types.Schema(type="STRING"),
                        "mode": types.Schema(type="STRING", description="'dynamic' or 'static'"),
                        "horizon_hours": types.Schema(type="INTEGER"),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="get_data_source_registry",
                description="Get the data-source registry for a study area, including resolution, CRS, provenance category (Observed/Derived/Modelled/Proxy/Missing), and limitations.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={"study_area_id": types.Schema(type="STRING")},
                ),
            ),
            types.FunctionDeclaration(
                name="get_risk_zone_areas",
                description="Get exact WGS84 geodesic area statistics (m2, ha, km2, %) for each risk zone (Very Low, Low, Moderate, High, Very High, Unclassified) and area reconciliation.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "study_area_id": types.Schema(type="STRING"),
                        "mode": types.Schema(type="STRING", description="'dynamic' or 'static'"),
                        "horizon_hours": types.Schema(type="INTEGER"),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="get_validation_metrics",
                description="Get empirical landslide inventory validation metrics (ROC AUC, precision, recall, F1, confusion matrix, spatial holdout) or unavailable notice.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={"study_area_id": types.Schema(type="STRING")},
                ),
            ),
            types.FunctionDeclaration(
                name="get_model_uncertainty",
                description="Get model uncertainty, data completeness, effective resolution, proxy criteria, and AHP weight/threshold sensitivity analysis.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={"study_area_id": types.Schema(type="STRING")},
                ),
            ),
            types.FunctionDeclaration(
                name="compare_study_areas",
                description="Compare two study areas on total area, high/very-high risk area (km2 and %), and dynamic hazard.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "study_area_a": types.Schema(type="STRING"),
                        "study_area_b": types.Schema(type="STRING"),
                    },
                    required=["study_area_a", "study_area_b"],
                ),
            ),
            types.FunctionDeclaration(
                name="find_high_risk_zones",
                description="Find High and Very High risk zones, their total area (km2, ha, %), and top hazard cells.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "study_area_id": types.Schema(type="STRING"),
                        "horizon_hours": types.Schema(type="INTEGER"),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="analyze_polygon_risk",
                description="Summarize risk zone areas and mean susceptibility/hazard inside a GeoJSON polygon.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "study_area_id": types.Schema(type="STRING"),
                        "polygon_geojson": types.Schema(type="OBJECT"),
                    },
                    required=["polygon_geojson"],
                ),
            ),
            types.FunctionDeclaration(
                name="explain_cell_score",
                description="Explain why a specific grid cell received its susceptibility and dynamic hazard scores, showing criterion contributions and terrain factors.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "cell_id": types.Schema(type="INTEGER"),
                        "study_area_id": types.Schema(type="STRING"),
                        "horizon_hours": types.Schema(type="INTEGER"),
                    },
                    required=["cell_id"],
                ),
            ),
            types.FunctionDeclaration(
                name="request_map_action",
                description="Request a validated 3D/2D map action on the frontend.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "action_type": types.Schema(
                            type="STRING",
                            description="One of: fly_to_location, select_study_area, select_risk_cell, set_forecast_horizon, set_map_layer, highlight_returned_cells, compare_snapshots",
                        ),
                        "params": types.Schema(type="OBJECT"),
                    },
                    required=["action_type", "params"],
                ),
            ),
        ]

        context_line = f"[Active Context: study_area_id={study_area_id or 'active'}, horizon_hours={horizon_hours}, selected_cell_id={selected_cell_id}]"
        contents = [f"{context_line}\nUser Question: {message}"]
        collected_actions: list[dict[str, Any]] = []
        tool_calls_executed: list[str] = []

        try:
            config = types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                tools=[types.Tool(function_declarations=tool_decls)],
                temperature=0.2,
            )

            response = client.models.generate_content(model=model, contents=contents, config=config)

            # Handle up to 4 rounds of function calls
            for _ in range(4):
                fn_calls = getattr(response, "function_calls", None) or []
                if not fn_calls:
                    break

                contents.append(response.candidates[0].content)
                fn_responses = []
                for fc in fn_calls:
                    fname = fc.name
                    fargs = dict(fc.args or {})
                    tool_calls_executed.append(fname)
                    try:
                        res = self.execute_tool(fname, fargs, collected_actions)
                    except Exception as tool_exc:
                        res = {"error": str(tool_exc)}
                    fn_responses.append(
                        types.Part.from_function_response(name=fname, response={"result": res})
                    )
                contents.append(types.Content(role="user", parts=fn_responses))
                response = client.models.generate_content(model=model, contents=contents, config=config)

            answer = (getattr(response, "text", None) or "").strip()
            if not answer:
                answer = "I retrieved the requested data, but the model returned an empty summary."

            return {
                "answer": answer,
                "model": model,
                "toolCallsExecuted": tool_calls_executed,
                "mapActions": collected_actions,
            }
        except Exception as exc:
            logger.warning("Gemini API error: %s", exc)
            raise ConnectionError("Gemini AI service request failed.") from exc
