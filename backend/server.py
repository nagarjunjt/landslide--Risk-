"""GeoRisk FastAPI REST API and React SPA static file server."""

import hmac
import math
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from .config import (
    DEFAULT_GRID_SIZE,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_THRESHOLDS,
    DEFAULT_WEIGHTS,
    FACTOR_KEYS,
    FRONTEND_DIST_DIR,
    MAX_REQUEST_BODY_BYTES,
    MONSOON_DEMO_RAIN,
    get_admin_token,
    get_refresh_interval_sec,
    is_scheduler_enabled,
)
from .ahp_engine import AHPConsistencyError, DEFAULT_STATIC_CRITERIA, compute_ahp
from .ai_service import GeminiAssistantService
from .data_providers import ProviderRegistry
from .data_registry import build_data_source_registry, compute_uncertainty_and_sensitivity
from .db import GeoRiskDatabase
from .dynamic_risk_engine import compute_dynamic_risk_for_study_area
from .exporters import build_geojson_export, build_inventory_csv, build_json_report, slugify
from .exposure_engine import compute_exposure_summary, fetch_osm_exposure, parse_uploaded_exposure_geojson, simulate_landslide_runout
from .external_apis import fetch_copernicus_dem, fetch_live_weather, fetch_macrostrat_geology, geocode_nominatim
from .migration import find_legacy_study_areas, migrate_all_legacy_study_areas
from .raster_gis import compute_risk_zone_areas, generate_risk_zone_polygons_geojson
from .validation_engine import run_landslide_validation
from .gis_engine import (
    build_grid_cells,
    compute_ahp_consistency_ratio,
    compute_bbox_and_centroid,
    compute_polygon_area_km2,
    compute_susceptibility,
    generate_dem_hotspots,
    inspect_point,
    normalize_geojson_geometry,
    populate_dem_slopes,
    synthetic_elevations,
)
from .presets import INDIA_BOUNDARY_GEOJSON, PRESET_BY_ID, STUDY_AREA_PRESETS, create_circle_geojson
from .rainfall_engine import evaluate_rainfall_thresholds
from .scheduler import BackgroundRefreshManager, DynamicPipelineRunner
from .schemas import (
    AhpConfigRequest,
    AhpMatrixRequest,
    AnalyzeStudyAreaRequest,
    AssistantChatRequest,
    DynamicModelConfigRequest,
    InventoryCreateRequest,
    InventoryUpdateRequest,
    ScenarioRequest,
    WeatherModeRequest,
)


def _verify_admin_token(x_admin_token: Optional[str]):
    configured = get_admin_token()
    if not configured:
        raise HTTPException(
            status_code=503,
            detail="Administrative endpoints are disabled until GEORISK_ADMIN_TOKEN is configured.",
        )
    if not x_admin_token or not hmac.compare_digest(x_admin_token.strip(), configured):
        raise HTTPException(status_code=401, detail="Invalid or missing X-Admin-Token.")


def _compute_backtest(area: dict, inventory: list[dict]) -> dict:
    """Event-based spatial validation against inventory points; never fabricates accuracy."""
    dem_grid = area.get("demGrid") or []
    active_cells = [c for c in dem_grid if c.get("inside", True)]
    if len(inventory) < 3 or len(active_cells) < 6:
        return {
            "sufficient": False,
            "message": "Validation data insufficient",
            "inventoryCount": len(inventory),
            "activeCellCount": len(active_cells),
        }

    pos_ids = set()
    for pt in inventory:
        nearest = min(active_cells, key=lambda c: math.hypot(pt["lat"] - c["lat"], pt["lng"] - c["lng"]))
        pos_ids.add(nearest["id"])

    positives = [c for c in active_cells if c["id"] in pos_ids]
    negatives = [c for c in active_cells if c["id"] not in pos_ids]
    if len(positives) < 2 or len(negatives) < 2:
        return {
            "sufficient": False,
            "message": "Validation data insufficient",
            "inventoryCount": len(inventory),
            "activeCellCount": len(active_cells),
        }

    # Evaluate classification at LSI >= 3.35 (High / Very High)
    tp = sum(1 for c in positives if c["lsi"] >= 3.35)
    fn = len(positives) - tp
    fp = sum(1 for c in negatives if c["lsi"] >= 3.35)
    tn = len(negatives) - fp

    precision = round(tp / max(1, tp + fp), 3)
    recall = round(tp / max(1, tp + fn), 3)
    f1 = round((2 * precision * recall) / max(1e-9, precision + recall), 3) if (precision + recall) > 0 else 0.0

    # Empirical ROC-AUC
    thresholds = sorted({c["lsi"] for c in active_cells} | {5.01, 0.99}, reverse=True)
    pts = []
    for t in thresholds:
        t_tp = sum(1 for c in positives if c["lsi"] >= t)
        t_fp = sum(1 for c in negatives if c["lsi"] >= t)
        pts.append((t_fp / len(negatives), t_tp / len(positives)))
    pts.sort(key=lambda p: (p[0], p[1]))
    auc = 0.0
    for i in range(1, len(pts)):
        x0, y0 = pts[i - 1]
        x1, y1 = pts[i]
        auc += (x1 - x0) * (y0 + y1) * 0.5

    return {
        "sufficient": True,
        "message": "Calculated from active grid cells vs persisted inventory events",
        "inventoryCount": len(inventory),
        "positiveCells": len(positives),
        "negativeCells": len(negatives),
        "rocAuc": round(max(0.0, min(1.0, auc)), 3),
        "precision": precision,
        "recall": recall,
        "f1Score": f1,
        "confusionMatrix": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "rocCurve": [{"fpr": round(p[0], 3), "tpr": round(p[1], 3)} for p in pts],
    }


class GeoRiskService:
    """Application service coordinating GIS engine, external feeds, dynamic pipeline, and SQLite repository."""

    def __init__(
        self,
        db: GeoRiskDatabase,
        allow_external_network: bool = True,
        registry: Optional[ProviderRegistry] = None,
    ):
        self.db = db
        self.allow_external_network = allow_external_network
        self.registry = registry or ProviderRegistry()
        self.pipeline = DynamicPipelineRunner(
            db=self.db,
            registry=self.registry,
            allow_external_network=allow_external_network,
        )
        self.db.ensure_seeded()

    def _compute_for_area(self, area, cfg):
        inventory = self.db.list_inventory(area["id"])
        ahp_cfg = self.db.get_active_ahp_model_config()
        updated_grid, computed = compute_susceptibility(
            area["demGrid"],
            area["demStats"],
            area["areaKm2"],
            area["liveWeather"],
            cfg["weatherMode"],
            cfg["weights"],
            cfg["thresholds"],
            inventory,
            ahp_config=ahp_cfg,
        )
        area["demGrid"] = updated_grid
        return area, inventory, computed

    def _get_dynamic_bundle(self, area_id: str) -> dict:
        horizons = {}
        for h in (0, 6, 12, 24, 48):
            snap = self.db.get_latest_dynamic_risk(area_id, horizon_hours=h)
            if snap:
                horizons[str(h)] = snap
        acc = self.db.get_latest_rainfall_accumulation(area_id)
        return {
            "current": horizons.get("0"),
            "horizons": horizons,
            "accumulations": acc,
            "dataSources": self.db.list_data_source_status(),
            "modelConfig": self.db.get_active_dynamic_model_config(),
        }

    def get_bootstrap_payload(self):
        cfg = self.db.get_config()
        active_id = cfg.get("activeStudyAreaId") or "kodagu"
        area = self.db.get_study_area(active_id)
        if not area:
            self.db.ensure_seeded()
            cfg = self.db.get_config()
            area = self.db.get_study_area(cfg["activeStudyAreaId"])

        area, inventory, computed = self._compute_for_area(area, cfg)
        presets_summary = [
            {
                "id": p["id"],
                "name": p["name"],
                "shortLabel": p["shortLabel"],
                "region": p["region"],
                "center": p["center"],
            }
            for p in STUDY_AREA_PRESETS
        ]
        return {
            "config": cfg,
            "cr": compute_ahp_consistency_ratio(cfg["weights"]),
            "demoRain": MONSOON_DEMO_RAIN,
            "presets": presets_summary,
            "indiaBoundary": INDIA_BOUNDARY_GEOJSON,
            "studyArea": area,
            "inventory": inventory,
            "computed": computed,
            "savedStudyAreas": self.db.list_study_areas(),
            "snapshots": self.db.list_snapshots(12),
            "alerts": self.db.list_alerts(12),
            "alertEvents": self.db.list_alert_events(20),
            "dynamic": self._get_dynamic_bundle(area["id"]),
            "ahpModelConfig": self.db.get_active_ahp_model_config(),
        }

    def get_study_area_readonly(self, area_id: str):
        area = self.db.get_study_area(area_id)
        if not area:
            return None
        cfg = self.db.get_config()
        area, inventory, computed = self._compute_for_area(area, cfg)
        return {
            "config": cfg,
            "cr": compute_ahp_consistency_ratio(cfg["weights"]),
            "studyArea": area,
            "inventory": inventory,
            "computed": computed,
            "dynamic": self._get_dynamic_bundle(area["id"]),
        }

    def analyze_study_area(self, payload: dict):
        preset_id = payload.get("presetId")
        preset = PRESET_BY_ID.get(preset_id) if preset_id else None

        if preset:
            name = preset["name"]
            source = "Preset"
            raw_geom = preset["geojson"]
            base_elev = preset["baseElev"]
            relief_scale = preset["reliefScale"]
            preset_hotspots = preset["hotspots"]
            area_id = preset["id"]
        else:
            name = (payload.get("name") or "Custom Study Area").strip()
            source = (payload.get("source") or "Custom").strip()
            raw_geom = payload.get("geojson")
            if not raw_geom and payload.get("lat") is not None and payload.get("lng") is not None:
                radius = float(payload.get("radiusKm") or 12)
                raw_geom = create_circle_geojson(float(payload["lat"]), float(payload["lng"]), radius, 32)
            base_elev = float(payload.get("baseElev") or 750)
            relief_scale = float(payload.get("reliefScale") or 650)
            preset_hotspots = payload.get("hotspots")
            area_id = payload.get("id")

        geom = normalize_geojson_geometry(raw_geom)
        if not geom:
            raise ValueError("Invalid GeoJSON geometry — provide a Polygon, MultiPolygon, or FeatureCollection.")

        spatial = compute_bbox_and_centroid(geom)
        bbox = spatial["bbox"]
        centroid = spatial["centroid"]
        area_km2 = compute_polygon_area_km2(geom)
        grid_size = 9 if area_km2 >= 100_000 else DEFAULT_GRID_SIZE
        cells, sample_lats, sample_lngs, d_lat, d_lng = build_grid_cells(geom, bbox, grid_size=grid_size)

        if self.allow_external_network:
            elevs, dem_live = fetch_copernicus_dem(sample_lats, sample_lngs)
            live_weather, weather_live = fetch_live_weather(centroid[0], centroid[1])
            fetch_macrostrat_geology(cells)
        else:
            elevs, dem_live = None, False
            live_weather, weather_live = (
                {
                    "current24h": 16.4,
                    "soilMoisturePct": 33.5,
                    "tempC": 22.8,
                    "dailyLabels": ["D-3", "D-2", "D-1", "Today", "D+1", "D+2", "D+3"],
                    "dailyValues": [6.2, 11.4, 14.8, 16.4, 19.0, 12.5, 8.0],
                },
                False,
            )

        if not dem_live or not elevs:
            elevs = synthetic_elevations(cells, base_elev, relief_scale)

        cells, dem_stats = populate_dem_slopes(cells, elevs, centroid, d_lat, d_lng, grid_size=grid_size)
        cfg = self.db.get_config()
        rain_for_hotspots = MONSOON_DEMO_RAIN if cfg["weatherMode"] == "demo" else live_weather

        ahp_cfg = self.db.get_active_ahp_model_config()
        cells, computed = compute_susceptibility(
            cells, dem_stats, area_km2, live_weather, cfg["weatherMode"], cfg["weights"], cfg["thresholds"], ahp_config=ahp_cfg
        )

        hotspots = preset_hotspots
        if hotspots is None:
            hotspots = generate_dem_hotspots(name, cells, rain_for_hotspots)

        saved = self.db.save_study_area(
            area_id=area_id,
            name=name,
            source=source,
            preset_id=preset_id,
            geojson=geom,
            bbox=bbox,
            centroid=centroid,
            area_km2=area_km2,
            dem_live=dem_live,
            weather_live=weather_live,
            dem_grid=cells,
            dem_stats=dem_stats,
            live_weather=live_weather,
            hotspots=hotspots,
            set_active=True,
            computed=None,
            weights=cfg["weights"],
            weather_mode=cfg["weatherMode"],
        )

        saved, inventory, computed = self._compute_for_area(saved, cfg)
        self.db.record_snapshot_and_alert(
            saved["id"], saved["name"], cfg["weatherMode"], saved["liveWeather"], computed, cfg["weights"]
        )

        # Also refresh dynamic pipeline (Stage B) if external network is enabled or cached obs exist
        self.pipeline.refresh_study_area(saved, fetch_remote=self.allow_external_network)

        return {
            "config": cfg,
            "cr": compute_ahp_consistency_ratio(cfg["weights"]),
            "studyArea": saved,
            "inventory": inventory,
            "computed": computed,
            "savedStudyAreas": self.db.list_study_areas(),
            "snapshots": self.db.list_snapshots(12),
            "alerts": self.db.list_alerts(12),
            "alertEvents": self.db.list_alert_events(20),
            "dynamic": self._get_dynamic_bundle(saved["id"]),
        }

    def activate_study_area(self, area_id: str):
        area = self.db.get_study_area(area_id)
        if not area:
            return None
        cfg = self.db.update_config(active_study_area_id=area_id)
        area, inventory, computed = self._compute_for_area(area, cfg)
        return {
            "config": cfg,
            "cr": compute_ahp_consistency_ratio(cfg["weights"]),
            "studyArea": area,
            "inventory": inventory,
            "computed": computed,
            "savedStudyAreas": self.db.list_study_areas(),
            "snapshots": self.db.list_snapshots(12),
            "alerts": self.db.list_alerts(12),
            "alertEvents": self.db.list_alert_events(20),
            "dynamic": self._get_dynamic_bundle(area["id"]),
            "ahpModelConfig": self.db.get_active_ahp_model_config(),
        }

    def update_ahp_config(self, payload: dict):
        cfg = self.db.get_config()
        raw_weights = payload.get("weights") or cfg["weights"]
        cleaned_weights = {}
        for k in FACTOR_KEYS:
            cleaned_weights[k] = max(0.01, float(raw_weights.get(k, DEFAULT_WEIGHTS[k])))
        total = sum(cleaned_weights.values()) or 1.0
        normalized = {k: round(max(0.01, cleaned_weights[k] / total), 2) for k in FACTOR_KEYS}
        diff = round(1.0 - sum(normalized.values()), 2)
        if diff != 0.0:
            max_key = max(FACTOR_KEYS, key=lambda k: normalized[k])
            normalized[max_key] = round(max(0.01, normalized[max_key] + diff), 2)
        cleaned_weights = normalized

        raw_thresh = payload.get("thresholds") or cfg["thresholds"]
        cleaned_thresh = {
            "rainMm": float(raw_thresh.get("rainMm", DEFAULT_THRESHOLDS["rainMm"])),
            "riskScore": float(raw_thresh.get("riskScore", DEFAULT_THRESHOLDS["riskScore"])),
        }

        cfg = self.db.update_config(weights=cleaned_weights, thresholds=cleaned_thresh)
        area = self.db.get_study_area(cfg["activeStudyAreaId"])
        if not area:
            raise ValueError("No active study area found.")
        area, inventory, computed = self._compute_for_area(area, cfg)
        self.db.record_snapshot_and_alert(
            area["id"], area["name"], cfg["weatherMode"], area["liveWeather"], computed, cfg["weights"]
        )
        # Recompute Stage B since Stage A susceptibility changed
        self.pipeline.recalculate_only(area)
        return {
            "config": cfg,
            "cr": compute_ahp_consistency_ratio(cfg["weights"]),
            "studyArea": area,
            "inventory": inventory,
            "computed": computed,
            "snapshots": self.db.list_snapshots(12),
            "alerts": self.db.list_alerts(12),
            "alertEvents": self.db.list_alert_events(20),
            "dynamic": self._get_dynamic_bundle(area["id"]),
            "ahpModelConfig": self.db.get_active_ahp_model_config(),
        }

    def set_weather_mode(self, mode: str):
        if mode not in ("demo", "live"):
            raise ValueError("weatherMode must be 'demo' or 'live'.")
        cfg = self.db.update_config(weather_mode=mode)
        area = self.db.get_study_area(cfg["activeStudyAreaId"])
        if not area:
            raise ValueError("No active study area found.")
        area, inventory, computed = self._compute_for_area(area, cfg)
        self.db.record_snapshot_and_alert(
            area["id"], area["name"], cfg["weatherMode"], area["liveWeather"], computed, cfg["weights"]
        )
        return {
            "config": cfg,
            "cr": compute_ahp_consistency_ratio(cfg["weights"]),
            "studyArea": area,
            "inventory": inventory,
            "computed": computed,
            "snapshots": self.db.list_snapshots(12),
            "alerts": self.db.list_alerts(12),
            "alertEvents": self.db.list_alert_events(20),
            "dynamic": self._get_dynamic_bundle(area["id"]),
            "ahpModelConfig": self.db.get_active_ahp_model_config(),
        }


def create_app(
    db: Optional[GeoRiskDatabase] = None,
    allow_external_network: bool = True,
    frontend_dist_dir: Path = FRONTEND_DIST_DIR,
    registry: Optional[ProviderRegistry] = None,
    enable_scheduler: bool = False,
    assistant_service: Optional[GeminiAssistantService] = None,
) -> FastAPI:
    """Build and configure the GeoRisk FastAPI application."""
    database = db or GeoRiskDatabase()
    service = GeoRiskService(db=database, allow_external_network=allow_external_network, registry=registry)
    ai_assistant = assistant_service or GeminiAssistantService(db=database)
    scheduler_mgr = (
        BackgroundRefreshManager(database, service.pipeline, interval_sec=get_refresh_interval_sec())
        if (enable_scheduler and is_scheduler_enabled())
        else None
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if scheduler_mgr:
            scheduler_mgr.start()
        yield
        if scheduler_mgr:
            scheduler_mgr.stop()

    fast_app = FastAPI(
        title="GeoRisk — Dynamic Landslide Risk & Forecasting API",
        version="2.1.0",
        description="Dynamic Web GIS and Early Warning platform for landslide susceptibility and hazard forecasting.",
        lifespan=lifespan,
    )

    fast_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @fast_app.middleware("http")
    async def limit_request_body(request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > MAX_REQUEST_BODY_BYTES:
            return JSONResponse(status_code=413, content={"error": "Request payload exceeds 10 MB limit."})
        return await call_next(request)

    def _resolve_area(study_area_id: Optional[str]):
        cfg = service.db.get_config()
        aid = study_area_id or cfg.get("activeStudyAreaId") or "kodagu"
        area = service.db.get_study_area(aid)
        if not area:
            raise HTTPException(status_code=404, detail="Study area not found")
        return area, cfg

    # ---------------- Core & Legacy Routes ----------------

    @fast_app.get("/api/health")
    def api_health():
        return {"status": "ok", "database": "sqlite", "service": "GeoRisk FastAPI", "version": "2.1.0"}

    @fast_app.get("/api/bootstrap")
    def api_bootstrap():
        return service.get_bootstrap_payload()

    @fast_app.get("/api/geocode")
    def api_geocode(q: str = Query(default="")):
        if service.allow_external_network:
            return geocode_nominatim(q)
        q_low = q.lower()
        matches = [
            {"id": p["id"], "name": p["name"], "region": p["region"]}
            for p in STUDY_AREA_PRESETS
            if q_low in p["name"].lower() or q_low in p["region"].lower()
        ]
        return {"results": [], "live": False, "fallbackPresets": matches}

    @fast_app.get("/api/study-areas")
    def api_list_study_areas():
        return {"studyAreas": service.db.list_study_areas()}

    @fast_app.get("/api/study-areas/{area_id}")
    def api_get_study_area(area_id: str):
        res = service.get_study_area_readonly(area_id)
        if not res:
            raise HTTPException(status_code=404, detail="Study area not found")
        return res

    @fast_app.post("/api/study-areas/analyze")
    def api_analyze_study_area(body: AnalyzeStudyAreaRequest):
        try:
            return service.analyze_study_area(body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fast_app.post("/api/study-areas/{area_id}/activate")
    def api_activate_study_area(area_id: str):
        res = service.activate_study_area(area_id)
        if not res:
            raise HTTPException(status_code=404, detail="Study area not found")
        return res

    @fast_app.delete("/api/study-areas/{area_id}")
    def api_delete_study_area(area_id: str):
        ok, msg = service.db.delete_study_area(area_id)
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"deleted": True, "savedStudyAreas": service.db.list_study_areas()}

    @fast_app.put("/api/config/ahp")
    def api_update_ahp(body: AhpConfigRequest):
        try:
            return service.update_ahp_config(body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fast_app.put("/api/config/weather-mode")
    def api_set_weather_mode(body: WeatherModeRequest):
        try:
            return service.set_weather_mode(body.weatherMode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fast_app.get("/api/inventory")
    def api_list_inventory(study_area_id: Optional[str] = Query(default=None)):
        cfg = service.db.get_config()
        area_id = study_area_id or cfg["activeStudyAreaId"]
        return {"inventory": service.db.list_inventory(area_id)}

    @fast_app.post("/api/inventory", status_code=201)
    def api_create_inventory(body: InventoryCreateRequest):
        cfg = service.db.get_config()
        area_id = body.studyAreaId or cfg["activeStudyAreaId"]
        area = service.db.get_study_area(area_id)
        if not area:
            raise HTTPException(status_code=404, detail="Study area not found")
        created = service.db.add_inventory_event(area_id, body.model_dump())
        area, inventory, computed = service._compute_for_area(area, cfg)
        return {"item": created, "inventory": inventory, "computed": computed}

    @fast_app.put("/api/inventory/{event_id}")
    def api_update_inventory(event_id: int, body: InventoryUpdateRequest):
        updated = service.db.update_inventory_event(event_id, body.model_dump(exclude_none=True))
        if not updated:
            raise HTTPException(status_code=404, detail="Inventory record not found")
        cfg = service.db.get_config()
        area = service.db.get_study_area(updated["studyAreaId"])
        area, inventory, computed = service._compute_for_area(area, cfg)
        return {"item": updated, "inventory": inventory, "computed": computed}

    @fast_app.delete("/api/inventory/{event_id}")
    def api_delete_inventory(event_id: int):
        ok = service.db.delete_inventory_event(event_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Inventory record not found")
        cfg = service.db.get_config()
        area = service.db.get_study_area(cfg["activeStudyAreaId"])
        area, inventory, computed = service._compute_for_area(area, cfg)
        return {"deleted": True, "inventory": inventory, "computed": computed}

    @fast_app.get("/api/point-inspect")
    def api_point_inspect(lat: float = Query(..., ge=-90.0, le=90.0), lng: float = Query(..., ge=-180.0, le=180.0)):
        cfg = service.db.get_config()
        area = service.db.get_study_area(cfg["activeStudyAreaId"])
        if not area:
            raise HTTPException(status_code=404, detail="No active study area")
        area, _, _ = service._compute_for_area(area, cfg)
        info = inspect_point(lat, lng, area["demGrid"], area["name"])
        if not info:
            raise HTTPException(status_code=404, detail="No active DEM grid")
        return info

    @fast_app.get("/api/snapshots")
    def api_snapshots():
        return {"snapshots": service.db.list_snapshots(20)}

    # ---------------- Dynamic Weather, Rainfall, Risk & Alert Routes ----------------

    @fast_app.get("/api/weather/current")
    def api_weather_current(study_area_id: Optional[str] = Query(default=None)):
        area, _ = _resolve_area(study_area_id)
        obs = service.db.list_weather_observations(area["id"], limit=1, offset=0)
        return {
            "studyAreaId": area["id"],
            "available": len(obs) > 0,
            "observation": obs[0] if obs else None,
        }

    @fast_app.get("/api/weather/forecast")
    def api_weather_forecast(
        study_area_id: Optional[str] = Query(default=None),
        limit: int = Query(default=72, ge=1, le=240),
        offset: int = Query(default=0, ge=0),
    ):
        area, _ = _resolve_area(study_area_id)
        all_fc = service.db.get_latest_forecasts(area["id"])
        sliced = all_fc[offset:offset + limit]
        return {
            "studyAreaId": area["id"],
            "total": len(all_fc),
            "limit": limit,
            "offset": offset,
            "forecasts": sliced,
        }

    @fast_app.get("/api/weather/history")
    def api_weather_history(
        study_area_id: Optional[str] = Query(default=None),
        limit: int = Query(default=168, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        area, _ = _resolve_area(study_area_id)
        obs = service.db.list_weather_observations(area["id"], limit=limit, offset=offset)
        return {
            "studyAreaId": area["id"],
            "limit": limit,
            "offset": offset,
            "observations": obs,
        }

    @fast_app.get("/api/rainfall/accumulations")
    def api_rainfall_accumulations(study_area_id: Optional[str] = Query(default=None)):
        area, _ = _resolve_area(study_area_id)
        acc = service.db.get_latest_rainfall_accumulation(area["id"])
        return {
            "studyAreaId": area["id"],
            "available": acc is not None,
            "accumulations": acc,
        }

    @fast_app.get("/api/rainfall/thresholds")
    def api_rainfall_thresholds(study_area_id: Optional[str] = Query(default=None)):
        area, _ = _resolve_area(study_area_id)
        acc = service.db.get_latest_rainfall_accumulation(area["id"])
        return {
            "studyAreaId": area["id"],
            "evaluation": evaluate_rainfall_thresholds(acc, region_name=area["name"]),
        }

    @fast_app.get("/api/risk/current")
    def api_risk_current(study_area_id: Optional[str] = Query(default=None)):
        area, _ = _resolve_area(study_area_id)
        snap = service.db.get_latest_dynamic_risk(area["id"], horizon_hours=0)
        return {
            "studyAreaId": area["id"],
            "available": snap is not None,
            "snapshot": snap,
            "modelConfig": service.db.get_active_dynamic_model_config(),
        }

    @fast_app.get("/api/risk/forecast")
    def api_risk_forecast(
        study_area_id: Optional[str] = Query(default=None),
        horizon: Optional[int] = Query(default=None, ge=1, le=72),
    ):
        area, _ = _resolve_area(study_area_id)
        if horizon is not None:
            snap = service.db.get_latest_dynamic_risk(area["id"], horizon_hours=horizon)
            return {
                "studyAreaId": area["id"],
                "horizonHours": horizon,
                "available": snap is not None,
                "snapshot": snap,
            }
        horizons = {}
        for h in (6, 12, 24, 48):
            s = service.db.get_latest_dynamic_risk(area["id"], horizon_hours=h)
            if s:
                horizons[str(h)] = s
        return {"studyAreaId": area["id"], "horizons": horizons}

    @fast_app.get("/api/risk/timeline")
    def api_risk_timeline(
        study_area_id: Optional[str] = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ):
        area, _ = _resolve_area(study_area_id)
        items = service.db.list_dynamic_risk_timeline(area["id"], limit=limit, offset=offset)
        return {"studyAreaId": area["id"], "limit": limit, "offset": offset, "timeline": items}

    @fast_app.get("/api/risk/regions")
    def api_risk_regions():
        return {"regions": service.db.list_latest_dynamic_regions()}

    @fast_app.post("/api/risk/refresh")
    def api_risk_refresh(study_area_id: Optional[str] = Query(default=None)):
        area, _ = _resolve_area(study_area_id)
        summary = service.pipeline.refresh_study_area(area, fetch_remote=service.allow_external_network)
        return {
            "refreshed": True,
            "summary": summary,
            "dynamic": service._get_dynamic_bundle(area["id"]),
            "alertEvents": service.db.list_alert_events(20),
        }

    @fast_app.get("/api/alerts")
    def api_alerts(
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        state: Optional[str] = Query(default=None),
    ):
        return {
            "alerts": service.db.list_alerts(limit),
            "alertEvents": service.db.list_alert_events(limit=limit, offset=offset, state_filter=state),
        }

    @fast_app.get("/api/alerts/{alert_id}")
    def api_alert_detail(alert_id: int):
        ev = service.db.get_alert_event(alert_id)
        if not ev:
            raise HTTPException(status_code=404, detail="Alert not found")
        return {"alert": ev}

    @fast_app.post("/api/alerts/{alert_id}/ack")
    def api_ack_alert(alert_id: int):
        ok = service.db.acknowledge_alert(alert_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Alert not found")
        return {
            "alerts": service.db.list_alerts(12),
            "alertEvents": service.db.list_alert_events(20),
        }

    @fast_app.get("/api/data-sources/status")
    def api_data_sources_status():
        return {
            "registeredProviders": service.registry.list_names(),
            "sources": service.db.list_data_source_status(),
        }

    @fast_app.get("/api/backtest")
    def api_backtest(study_area_id: Optional[str] = Query(default=None)):
        area, cfg = _resolve_area(study_area_id)
        area, inventory, _ = service._compute_for_area(area, cfg)
        return _compute_backtest(area, inventory)

    # ---------------- Hypothetical Scenario & Gemini AI Assistant ----------------

    @fast_app.post("/api/risk/scenario")
    def api_risk_scenario(body: ScenarioRequest):
        area, _ = _resolve_area(body.studyAreaId)
        cfg = service.db.get_config()
        area, _, _ = service._compute_for_area(area, cfg)
        observations = service.db.list_weather_observations(area["id"], limit=360 * 9)
        if not observations:
            raise HTTPException(
                status_code=400,
                detail="No baseline weather observations available for scenario analysis; refresh live weather first.",
            )
        forecasts = service.db.get_latest_forecasts(area["id"])
        model_cfg = service.db.get_active_dynamic_model_config()

        baseline_snaps = compute_dynamic_risk_for_study_area(
            study_area=area,
            observations=observations,
            forecasts=forecasts,
            model_config=model_cfg,
        )
        baseline = next((s for s in baseline_snaps if s["horizon_hours"] == body.horizonHours), None)
        if not baseline:
            raise HTTPException(
                status_code=404,
                detail=f"Baseline snapshot for horizon +{body.horizonHours}h is unavailable.",
            )

        # Apply hypothetical delta strictly in-memory over selected windowHours & profile (never persisted to SQLite)
        win_hours = int(body.windowHours)
        base_hourly_delta = body.rainfallDeltaMm / float(win_hours)
        profile = body.intensityProfile
        target_sid = body.sampleId.strip() if body.sampleId and body.sampleId.strip() not in ("", "all") else None

        def _profile_multiplier(idx: int, total: int) -> float:
            if total <= 1 or profile == "uniform":
                return 1.0
            frac = idx / max(1, total - 1)
            if profile == "front_loaded":
                return 1.5 - frac  # 1.5x early -> 0.5x late (mean = 1.0)
            # peak_burst: 2.0x in final quarter, 0.67x earlier (mean ~ 1.0)
            return 2.0 if frac >= 0.75 else (2.0 / 3.0)

        hyp_obs = []
        n_obs = len(observations)
        for idx, o in enumerate(observations):
            copy_o = dict(o)
            sid = copy_o.get("sample_id") or "centroid"
            if target_sid is None or sid == target_sid:
                if copy_o.get("rainfall_mm") is not None:
                    mult = _profile_multiplier(idx, n_obs)
                    copy_o["rainfall_mm"] = round(max(0.0, float(copy_o["rainfall_mm"]) + base_hourly_delta * mult), 3)
                if copy_o.get("soil_moisture_pct") is not None:
                    copy_o["soil_moisture_pct"] = round(
                        max(5.0, min(80.0, float(copy_o["soil_moisture_pct"]) + body.soilMoistureDeltaPct)), 2
                    )
            hyp_obs.append(copy_o)

        hyp_fc = []
        n_fc = len(forecasts)
        for idx, fc in enumerate(forecasts):
            copy_fc = dict(fc)
            sid = copy_fc.get("sample_id") or "centroid"
            if target_sid is None or sid == target_sid:
                if copy_fc.get("precip_mm") is not None:
                    mult = _profile_multiplier(idx, n_fc)
                    copy_fc["precip_mm"] = round(max(0.0, float(copy_fc["precip_mm"]) + base_hourly_delta * mult), 3)
                if copy_fc.get("soil_moisture_pct") is not None:
                    copy_fc["soil_moisture_pct"] = round(
                        max(5.0, min(80.0, float(copy_fc["soil_moisture_pct"]) + body.soilMoistureDeltaPct)), 2
                    )
            hyp_fc.append(copy_fc)

        scen_snaps = compute_dynamic_risk_for_study_area(
            study_area=area,
            observations=hyp_obs,
            forecasts=hyp_fc,
            model_config=model_cfg,
        )
        scenario = next((s for s in scen_snaps if s["horizon_hours"] == body.horizonHours), None)
        if not scenario:
            raise HTTPException(status_code=500, detail="Could not compute scenario snapshot.")

        note_text = (
            "Uniform rainfall sensitivity analysis — hypothetical, not a forecast."
            if profile == "uniform"
            else f"Hypothetical sensitivity analysis ({profile} profile over {win_hours}h) — not a forecast."
        )

        exp_cached = service.db.get_exposure_features(area["id"])
        exp_baseline = None
        exp_scenario = None
        if exp_cached and exp_cached.get("features"):
            exp_baseline = compute_exposure_summary(
                area,
                exp_cached["features"],
                source_label=exp_cached["source"],
                dynamic_snapshot=baseline,
                mode="dynamic",
            )
            exp_scenario = compute_exposure_summary(
                area,
                exp_cached["features"],
                source_label=exp_cached["source"],
                dynamic_snapshot=scenario,
                mode="dynamic",
            )

        runout_sim = simulate_landslide_runout(
            area,
            scenario,
            scenario_cells=scenario["cells"],
            exposure_features=(exp_cached or {}).get("features") or [],
        )

        return {
            "hypothetical": True,
            "analysisType": f"{profile}_sensitivity_analysis",
            "windowHours": win_hours,
            "intensityProfile": profile,
            "sampleId": target_sid or "all",
            "label": body.label or f"Sensitivity ({body.rainfallDeltaMm:+.0f} mm/{win_hours}h, {body.soilMoistureDeltaPct:+.0f}% soil)",
            "note": note_text,
            "studyAreaId": area["id"],
            "horizonHours": body.horizonHours,
            "baseline": {
                "hazardScore": baseline["hazard_score"],
                "triggerScore": baseline["trigger_score"],
                "riskClass": baseline["risk_class"],
                "rain24hMm": baseline["factors"].get("rain24hMm"),
                "soilMoisturePct": baseline["factors"].get("soilMoisturePct"),
                "cells": baseline["cells"],
            },
            "scenario": {
                "hazardScore": scenario["hazard_score"],
                "triggerScore": scenario["trigger_score"],
                "riskClass": scenario["risk_class"],
                "rain24hMm": scenario["factors"].get("rain24hMm"),
                "soilMoisturePct": scenario["factors"].get("soilMoisturePct"),
                "cells": scenario["cells"],
            },
            "hazardDelta": round(scenario["hazard_score"] - baseline["hazard_score"], 4),
            "exposureBaseline": exp_baseline,
            "exposureScenario": exp_scenario,
            "runoutSimulation": runout_sim,
        }

    @fast_app.post("/api/assistant/chat")
    def api_assistant_chat(body: AssistantChatRequest):
        try:
            return ai_assistant.chat(
                message=body.message,
                study_area_id=body.studyAreaId,
                horizon_hours=body.horizonHours,
                selected_cell_id=body.selectedCellId,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ConnectionError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    # ---------------- Protected Administrative Routes ----------------

    @fast_app.get("/api/admin/risk-model/config")
    def api_admin_get_model_config(x_admin_token: Optional[str] = Header(default=None)):
        _verify_admin_token(x_admin_token)
        return {"config": service.db.get_active_dynamic_model_config()}

    @fast_app.post("/api/admin/risk-model/config")
    def api_admin_save_model_config(
        body: DynamicModelConfigRequest,
        x_admin_token: Optional[str] = Header(default=None),
    ):
        _verify_admin_token(x_admin_token)
        saved_cfg = service.db.save_dynamic_model_config(body.model_dump())
        cfg = service.db.get_config()
        area = service.db.get_study_area(cfg.get("activeStudyAreaId") or "kodagu")
        recalc = service.pipeline.recalculate_only(area) if area else None
        return {"config": saved_cfg, "recalculated": recalc}

    @fast_app.post("/api/admin/risk-model/recalculate")
    def api_admin_recalculate(
        study_area_id: Optional[str] = Query(default=None),
        x_admin_token: Optional[str] = Header(default=None),
    ):
        _verify_admin_token(x_admin_token)
        area, _ = _resolve_area(study_area_id)
        summary = service.pipeline.recalculate_only(area)
        return {"recalculated": True, "summary": summary}

    # ---------------- Authoritative AHP & Weighted Overlay Routes ----------------

    @fast_app.get("/api/ahp/config")
    def api_get_ahp_config():
        return {"ahpConfig": service.db.get_active_ahp_model_config()}

    @fast_app.get("/api/ahp/weighted-overlay")
    def api_get_weighted_overlay(study_area_id: Optional[str] = Query(default=None)):
        area, cfg = _resolve_area(study_area_id)
        area, _, computed = service._compute_for_area(area, cfg)
        ahp_cfg = service.db.get_active_ahp_model_config()
        return {
            "studyAreaId": area["id"],
            "ahpConfig": ahp_cfg,
            "weightedOverlay": computed.get("weightedOverlay"),
            "cells": [
                {
                    "id": c["id"],
                    "row": c["row"],
                    "col": c["col"],
                    "lat": c["lat"],
                    "lng": c["lng"],
                    "susceptibilityScore": c.get("susceptibilityScore"),
                    "lsi": c.get("lsi"),
                    "riskClass": c.get("riskClass"),
                    "incomplete": c.get("incomplete", False),
                    "standardizedCriteria": c.get("standardizedCriteria"),
                }
                for c in area["demGrid"]
                if c.get("inside", True)
            ],
        }

    @fast_app.post("/api/ahp/validate")
    def api_validate_ahp_matrix(body: AhpMatrixRequest):
        try:
            res = compute_ahp(
                body.criteria,
                body.matrix,
                cr_threshold=body.crThreshold,
                allow_inconsistent_override=True,
            )
            return res
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @fast_app.post("/api/admin/ahp/config")
    def api_admin_save_ahp_matrix(
        body: AhpMatrixRequest,
        x_admin_token: Optional[str] = Header(default=None),
    ):
        _verify_admin_token(x_admin_token)
        try:
            res = compute_ahp(
                body.criteria,
                body.matrix,
                cr_threshold=body.crThreshold,
                allow_inconsistent_override=body.allowInconsistentOverride,
            )
        except AHPConsistencyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        crit_meta_by_key = {c["key"]: c for c in DEFAULT_STATIC_CRITERIA}
        criteria_defs = [
            crit_meta_by_key.get(k, {"key": k, "label": k, "source": "Custom criterion", "is_proxy": False})
            for k in res["criteria"]
        ]
        saved = service.db.save_ahp_model_config({
            "modelVersion": body.modelVersion,
            "criteria": criteria_defs,
            "pairwiseMatrix": res["matrix"],
            "weights": res["weights"],
            "ci": res["ci"],
            "cr": res["cr"],
            "crThreshold": res["crThreshold"],
            "isConsistent": res["isConsistent"],
            "overrideUsed": res["overrideUsed"],
        })

        cfg = service.db.get_config()
        area = service.db.get_study_area(cfg.get("activeStudyAreaId") or "kodagu")
        if area:
            area, _, _ = service._compute_for_area(area, cfg)
            service.db.update_study_area_dem_grid(area["id"], area["demGrid"])
            service.pipeline.recalculate_only(area)

        return {"ahpConfig": saved}

    @fast_app.post("/api/admin/study-areas/migrate-legacy")
    def api_admin_migrate_legacy(x_admin_token: Optional[str] = Header(default=None)):
        _verify_admin_token(x_admin_token)
        pending = find_legacy_study_areas(service.db)
        report = migrate_all_legacy_study_areas(
            service.db,
            allow_external_network=service.allow_external_network,
            pipeline=service.pipeline,
        )
        return {"pendingBefore": pending, **report}

    @fast_app.get("/api/study-areas/{area_id}/accuracy-report")
    def api_study_area_accuracy_report(
        area_id: str,
        horizon_hours: int = Query(default=0, ge=0, le=48),
    ):
        area, cfg = _resolve_area(area_id)
        area, inv, computed = service._compute_for_area(area, cfg)
        ahp_cfg = service.db.get_active_ahp_model_config()
        snap = service.db.get_latest_dynamic_risk(area["id"], horizon_hours=horizon_hours)
        validation = computed.get("validation") or run_landslide_validation(area.get("demGrid") or [], inv)
        static_areas = compute_risk_zone_areas(area, None, mode="static")
        dynamic_areas = compute_risk_zone_areas(area, snap, mode="dynamic") if snap else None
        uncertainty = compute_uncertainty_and_sensitivity(area, ahp_cfg, validation, snap)
        registry = build_data_source_registry(area, snap, inv)
        return {
            "studyAreaId": area["id"],
            "studyAreaName": area["name"],
            "horizonHours": horizon_hours,
            "modelVersion": ahp_cfg.get("modelVersion"),
            "calibrated": False,
            "staticSusceptibilityAreas": static_areas,
            "dynamicHazardAreas": dynamic_areas,
            "validation": validation,
            "uncertainty": uncertainty,
            "dataRegistry": registry,
        }

    @fast_app.get("/api/study-areas/{area_id}/risk-zones.geojson")
    def api_study_area_risk_zones_geojson(
        area_id: str,
        mode: str = Query(default="dynamic"),
        horizon_hours: int = Query(default=0, ge=0, le=48),
    ):
        area, cfg = _resolve_area(area_id)
        area, _, _ = service._compute_for_area(area, cfg)
        m = "static" if mode == "static" else "dynamic"
        snap = service.db.get_latest_dynamic_risk(area["id"], horizon_hours=horizon_hours) if m == "dynamic" else None
        return generate_risk_zone_polygons_geojson(area, snap, mode=m)

    @fast_app.get("/api/study-areas/{area_id}/exposure")
    def api_study_area_exposure(
        area_id: str,
        mode: str = Query(default="dynamic"),
        horizon_hours: int = Query(default=0, ge=0, le=48),
        refresh: bool = Query(default=False),
    ):
        area, cfg = _resolve_area(area_id)
        area, _, _ = service._compute_for_area(area, cfg)
        m = "static" if mode == "static" else "dynamic"
        snap = service.db.get_latest_dynamic_risk(area["id"], horizon_hours=horizon_hours) if m == "dynamic" else None

        cached = service.db.get_exposure_features(area["id"])
        features = (cached or {}).get("features") or []
        source_label = (cached or {}).get("source") or "OpenStreetMap Overpass API"
        fetch_meta = None

        if (refresh or not cached) and service.allow_external_network:
            fetched, meta = fetch_osm_exposure(area["bbox"])
            fetch_meta = meta
            if fetched:
                saved = service.db.save_exposure_features(area["id"], "OpenStreetMap Overpass API", fetched)
                features = saved["features"]
                source_label = saved["source"]

        summary = compute_exposure_summary(
            area,
            features,
            source_label=source_label,
            dynamic_snapshot=snap,
            mode=m,
        )
        if fetch_meta and not summary["available"]:
            summary["fetchMeta"] = fetch_meta
        summary["studyAreaId"] = area["id"]
        summary["studyAreaName"] = area["name"]
        return summary

    @fast_app.get("/api/study-areas/{area_id}/runout-simulation")
    def api_study_area_runout_simulation(
        area_id: str,
        horizon_hours: int = Query(default=0, ge=0, le=48),
        reach_angle_deg: float = Query(default=22.0, ge=10.0, le=45.0),
    ):
        area, cfg = _resolve_area(area_id)
        area, _, _ = service._compute_for_area(area, cfg)
        snap = service.db.get_latest_dynamic_risk(area["id"], horizon_hours=horizon_hours)
        cached = service.db.get_exposure_features(area["id"])
        features = (cached or {}).get("features") or []
        sim = simulate_landslide_runout(
            area,
            snap,
            exposure_features=features,
            reach_angle_deg=reach_angle_deg,
        )
        sim["studyAreaId"] = area["id"]
        sim["studyAreaName"] = area["name"]
        return sim

    @fast_app.post("/api/study-areas/{area_id}/exposure/upload")
    def api_upload_study_area_exposure(area_id: str, body: dict):
        area, cfg = _resolve_area(area_id)
        area, _, _ = service._compute_for_area(area, cfg)
        try:
            features = parse_uploaded_exposure_geojson(body)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        saved = service.db.save_exposure_features(area["id"], "Uploaded Exposure GeoJSON", features)
        snap = service.db.get_latest_dynamic_risk(area["id"], horizon_hours=0)
        summary = compute_exposure_summary(
            area,
            saved["features"],
            source_label=saved["source"],
            dynamic_snapshot=snap,
            mode="dynamic" if snap else "static",
        )
        summary["studyAreaId"] = area["id"]
        summary["studyAreaName"] = area["name"]
        return summary

    @fast_app.get("/api/study-areas/{area_id}/runout-simulation")
    def api_study_area_runout_simulation(
        area_id: str,
        horizon_hours: int = Query(default=0, ge=0, le=48),
        reach_angle_deg: float = Query(default=22.0, ge=10.0, le=45.0),
    ):
        area, cfg = _resolve_area(area_id)
        area, _, _ = service._compute_for_area(area, cfg)
        snap = service.db.get_latest_dynamic_risk(area["id"], horizon_hours=horizon_hours)
        cached = service.db.get_exposure_features(area["id"])
        features = (cached or {}).get("features") or []
        sim = simulate_landslide_runout(
            area,
            snap,
            exposure_features=features,
            reach_angle_deg=reach_angle_deg,
        )
        sim["studyAreaId"] = area["id"]
        sim["studyAreaName"] = area["name"]
        return sim

    # ---------------- Exports & SPA Static Serving ----------------

    @fast_app.get("/api/export/{area_id}/{fmt}")
    def api_export(area_id: str, fmt: str):
        if fmt not in ("geojson", "csv", "json"):
            raise HTTPException(status_code=400, detail="Unsupported export format")
        area = service.db.get_study_area(area_id)
        if not area:
            raise HTTPException(status_code=404, detail="Study area not found")
        cfg = service.db.get_config()
        area, inventory, computed = service._compute_for_area(area, cfg)
        slug = slugify(area["name"])
        if fmt == "geojson":
            return Response(
                content=build_geojson_export(area, computed),
                media_type="application/geo+json; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="georisk_{slug}.geojson"'},
            )
        if fmt == "csv":
            return Response(
                content=build_inventory_csv(inventory),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="georisk_inventory_{slug}.csv"'},
            )
        return Response(
            content=build_json_report(area, cfg, computed, inventory),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="georisk_report_{slug}.json"'},
        )

    @fast_app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        dist_root = frontend_dist_dir.resolve()
        if not dist_root.is_dir():
            return JSONResponse(
                status_code=503,
                content={"error": "React frontend build not found. Run 'npm run build' inside frontend/."},
            )
        clean = full_path.lstrip("/")
        if clean:
            candidate = (dist_root / clean).resolve()
            if candidate.is_relative_to(dist_root) and candidate.is_file():
                return FileResponse(candidate)
        index_file = dist_root / "index.html"
        if index_file.is_file():
            return FileResponse(index_file)
        raise HTTPException(status_code=404, detail="Not found")

    return fast_app


app = create_app(enable_scheduler=True)


def run_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
    import uvicorn

    print(f"GeoRisk FastAPI Server listening at http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="info")
