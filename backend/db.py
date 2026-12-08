"""SQLite persistence layer for GeoRisk — Landslide Intelligence."""

import contextlib
import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .ahp_engine import DEFAULT_CRITERIA_KEYS, DEFAULT_PAIRWISE_MATRIX, DEFAULT_STATIC_CRITERIA, compute_ahp
from .config import DB_PATH, DEFAULT_DYNAMIC_MODEL_CONFIG, DEFAULT_THRESHOLDS, DEFAULT_WEIGHTS
from .weighted_overlay import STANDARDIZATION_VERSION, WEIGHTED_OVERLAY_METHOD
from .gis_engine import (
    build_grid_cells,
    compute_ahp_consistency_ratio,
    compute_bbox_and_centroid,
    compute_polygon_area_km2,
    compute_susceptibility,
    populate_dem_slopes,
    synthetic_elevations,
)
from .presets import PRESET_BY_ID


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class GeoRiskDatabase:
    """Thread-safe SQLite repository managing study areas, inventory, AHP config, snapshots, and alerts."""

    def __init__(self, db_path=None):
        self.db_path = Path(db_path) if db_path else DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            conn.execute("PRAGMA foreign_keys = ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self):
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS app_config (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    active_study_area_id TEXT,
                    weather_mode TEXT NOT NULL DEFAULT 'demo',
                    weights_json TEXT NOT NULL,
                    thresholds_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS study_areas (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    source TEXT NOT NULL,
                    preset_id TEXT,
                    geojson_json TEXT NOT NULL,
                    bbox_json TEXT NOT NULL,
                    centroid_json TEXT NOT NULL,
                    area_km2 INTEGER NOT NULL,
                    dem_live INTEGER NOT NULL DEFAULT 0,
                    weather_live INTEGER NOT NULL DEFAULT 0,
                    dem_grid_json TEXT NOT NULL,
                    dem_stats_json TEXT NOT NULL,
                    live_weather_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS inventory_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_area_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    region TEXT NOT NULL,
                    date TEXT NOT NULL,
                    lat REAL NOT NULL,
                    lng REAL NOT NULL,
                    slope INTEGER NOT NULL,
                    rain INTEGER NOT NULL,
                    severity TEXT NOT NULL,
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (study_area_id) REFERENCES study_areas(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS analysis_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_area_id TEXT NOT NULL,
                    study_area_name TEXT NOT NULL,
                    weather_mode TEXT NOT NULL,
                    rain_24h REAL NOT NULL,
                    composite_score REAL NOT NULL,
                    overall_risk TEXT NOT NULL,
                    high_risk_pct REAL NOT NULL,
                    cr REAL NOT NULL,
                    weights_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alert_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_area_id TEXT NOT NULL,
                    study_area_name TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    rain_24h REAL NOT NULL,
                    composite_score REAL NOT NULL,
                    message TEXT NOT NULL,
                    acknowledged INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS weather_observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_area_id TEXT NOT NULL,
                    sample_id TEXT NOT NULL DEFAULT 'centroid',
                    lat REAL NOT NULL,
                    lng REAL NOT NULL,
                    obs_time_utc TEXT NOT NULL,
                    retrieved_at_utc TEXT NOT NULL,
                    rainfall_mm REAL,
                    rainfall_intensity_mmh REAL,
                    soil_moisture_pct REAL,
                    temp_c REAL,
                    source TEXT NOT NULL,
                    product TEXT NOT NULL,
                    units TEXT NOT NULL DEFAULT 'mm,%,C',
                    quality_status TEXT NOT NULL DEFAULT 'valid',
                    UNIQUE(study_area_id, sample_id, source, obs_time_utc),
                    FOREIGN KEY (study_area_id) REFERENCES study_areas(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_obs_area_time ON weather_observations(study_area_id, obs_time_utc DESC);

                CREATE TABLE IF NOT EXISTS weather_forecasts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_area_id TEXT NOT NULL,
                    sample_id TEXT NOT NULL DEFAULT 'centroid',
                    lat REAL NOT NULL,
                    lng REAL NOT NULL,
                    init_time_utc TEXT NOT NULL,
                    valid_time_utc TEXT NOT NULL,
                    horizon_hours INTEGER NOT NULL,
                    forecast_model TEXT NOT NULL,
                    precip_mm REAL,
                    soil_moisture_pct REAL,
                    temp_c REAL,
                    source TEXT NOT NULL,
                    retrieved_at_utc TEXT NOT NULL,
                    quality_status TEXT NOT NULL DEFAULT 'valid',
                    UNIQUE(study_area_id, sample_id, source, init_time_utc, valid_time_utc),
                    FOREIGN KEY (study_area_id) REFERENCES study_areas(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_fc_area_valid ON weather_forecasts(study_area_id, valid_time_utc ASC);

                CREATE TABLE IF NOT EXISTS rainfall_accumulations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_area_id TEXT NOT NULL,
                    sample_id TEXT NOT NULL DEFAULT 'centroid',
                    computed_at_utc TEXT NOT NULL,
                    ref_time_utc TEXT NOT NULL,
                    source TEXT NOT NULL,
                    acc_1h_mm REAL,
                    acc_3h_mm REAL,
                    acc_6h_mm REAL,
                    acc_12h_mm REAL,
                    acc_24h_mm REAL,
                    acc_48h_mm REAL,
                    acc_72h_mm REAL,
                    acc_7d_mm REAL,
                    acc_15d_mm REAL,
                    peak_intensity_mmh REAL,
                    completeness_ratio REAL NOT NULL,
                    is_complete INTEGER NOT NULL DEFAULT 1,
                    FOREIGN KEY (study_area_id) REFERENCES study_areas(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_acc_area_time ON rainfall_accumulations(study_area_id, computed_at_utc DESC);

                CREATE TABLE IF NOT EXISTS risk_model_configs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    model_name TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    calibrated INTEGER NOT NULL DEFAULT 0,
                    config_json TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    UNIQUE(model_name, model_version)
                );

                CREATE TABLE IF NOT EXISTS exposure_features (
                    study_area_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    features_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (study_area_id) REFERENCES study_areas(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS dynamic_risk_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_area_id TEXT NOT NULL,
                    study_area_name TEXT NOT NULL,
                    horizon_hours INTEGER NOT NULL DEFAULT 0,
                    valid_time_utc TEXT NOT NULL,
                    init_time_utc TEXT,
                    static_score_mean REAL NOT NULL,
                    trigger_score REAL NOT NULL,
                    hazard_score REAL NOT NULL,
                    risk_class TEXT NOT NULL,
                    data_confidence REAL NOT NULL,
                    confidence_category TEXT NOT NULL,
                    is_stale INTEGER NOT NULL DEFAULT 0,
                    data_age_minutes REAL,
                    source_name TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    factors_json TEXT NOT NULL,
                    cells_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (study_area_id) REFERENCES study_areas(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_dyn_area_horizon ON dynamic_risk_snapshots(study_area_id, horizon_hours, created_at DESC);

                CREATE TABLE IF NOT EXISTS alert_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_area_id TEXT NOT NULL,
                    study_area_name TEXT NOT NULL,
                    horizon_hours INTEGER NOT NULL DEFAULT 0,
                    dedup_key TEXT NOT NULL,
                    state TEXT NOT NULL,
                    previous_state TEXT,
                    hazard_score REAL NOT NULL,
                    rain_24h_mm REAL,
                    rain_72h_mm REAL,
                    forecast_rain_mm REAL,
                    data_confidence REAL NOT NULL,
                    trigger_factors_json TEXT NOT NULL,
                    source_timestamp_utc TEXT,
                    model_version TEXT NOT NULL,
                    acknowledged INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    resolved_at TEXT,
                    FOREIGN KEY (study_area_id) REFERENCES study_areas(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_alert_events_dedup ON alert_events(dedup_key, state);

                CREATE TABLE IF NOT EXISTS data_source_status (
                    provider_name TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    last_attempt_utc TEXT,
                    last_success_utc TEXT,
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    latency_ms INTEGER,
                    last_error TEXT DEFAULT '',
                    metadata_json TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS ahp_model_configs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    model_version TEXT NOT NULL UNIQUE,
                    criteria_json TEXT NOT NULL,
                    pairwise_matrix_json TEXT NOT NULL,
                    weights_json TEXT NOT NULL,
                    ci REAL NOT NULL,
                    cr REAL NOT NULL,
                    cr_threshold REAL NOT NULL DEFAULT 0.10,
                    is_consistent INTEGER NOT NULL DEFAULT 1,
                    override_used INTEGER NOT NULL DEFAULT 0,
                    standardization_version TEXT NOT NULL,
                    weighted_overlay_method TEXT NOT NULL,
                    calibrated INTEGER NOT NULL DEFAULT 0,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                """
            )

            cfg = conn.execute("SELECT id FROM app_config WHERE id = 1").fetchone()
            if not cfg:
                conn.execute(
                    """
                    INSERT INTO app_config (id, active_study_area_id, weather_mode, weights_json, thresholds_json, updated_at)
                    VALUES (1, NULL, 'demo', ?, ?, ?)
                    """,
                    (json.dumps(DEFAULT_WEIGHTS), json.dumps(DEFAULT_THRESHOLDS), _utc_now()),
                )

            rmc = conn.execute("SELECT id FROM risk_model_configs WHERE is_active = 1").fetchone()
            if not rmc:
                conn.execute(
                    """
                    INSERT INTO risk_model_configs (model_name, model_version, calibrated, config_json, is_active, created_at)
                    VALUES (?, ?, ?, ?, 1, ?)
                    """,
                    (
                        DEFAULT_DYNAMIC_MODEL_CONFIG["model_name"],
                        DEFAULT_DYNAMIC_MODEL_CONFIG["model_version"],
                        int(bool(DEFAULT_DYNAMIC_MODEL_CONFIG["calibrated"])),
                        json.dumps(DEFAULT_DYNAMIC_MODEL_CONFIG),
                        _utc_now(),
                    ),
                )

            self._migrate_sample_id_columns(conn)

            ahp_row = conn.execute("SELECT id FROM ahp_model_configs WHERE is_active = 1").fetchone()
            if not ahp_row:
                ahp_res = compute_ahp(DEFAULT_CRITERIA_KEYS, DEFAULT_PAIRWISE_MATRIX)
                conn.execute(
                    """
                    INSERT INTO ahp_model_configs (
                        model_version, criteria_json, pairwise_matrix_json, weights_json,
                        ci, cr, cr_threshold, is_consistent, override_used,
                        standardization_version, weighted_overlay_method, calibrated, is_active, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?)
                    """,
                    (
                        "ahp-wo-1.0.0",
                        json.dumps(DEFAULT_STATIC_CRITERIA),
                        json.dumps(ahp_res["matrix"]),
                        json.dumps(ahp_res["weights"]),
                        ahp_res["ci"],
                        ahp_res["cr"],
                        ahp_res["crThreshold"],
                        int(ahp_res["isConsistent"]),
                        int(ahp_res["overrideUsed"]),
                        STANDARDIZATION_VERSION,
                        WEIGHTED_OVERLAY_METHOD,
                        _utc_now(),
                    ),
                )

    def _migrate_sample_id_columns(self, conn):
        """Non-destructively add sample_id column & updated unique constraint if migrating from v2.0."""
        obs_cols = {r["name"] for r in conn.execute("PRAGMA table_info(weather_observations)").fetchall()}
        if "sample_id" not in obs_cols:
            conn.executescript(
                """
                ALTER TABLE weather_observations RENAME TO weather_observations_old;
                CREATE TABLE weather_observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_area_id TEXT NOT NULL,
                    sample_id TEXT NOT NULL DEFAULT 'centroid',
                    lat REAL NOT NULL,
                    lng REAL NOT NULL,
                    obs_time_utc TEXT NOT NULL,
                    retrieved_at_utc TEXT NOT NULL,
                    rainfall_mm REAL,
                    rainfall_intensity_mmh REAL,
                    soil_moisture_pct REAL,
                    temp_c REAL,
                    source TEXT NOT NULL,
                    product TEXT NOT NULL,
                    units TEXT NOT NULL DEFAULT 'mm,%,C',
                    quality_status TEXT NOT NULL DEFAULT 'valid',
                    UNIQUE(study_area_id, sample_id, source, obs_time_utc),
                    FOREIGN KEY (study_area_id) REFERENCES study_areas(id) ON DELETE CASCADE
                );
                INSERT INTO weather_observations (
                    id, study_area_id, sample_id, lat, lng, obs_time_utc, retrieved_at_utc,
                    rainfall_mm, rainfall_intensity_mmh, soil_moisture_pct, temp_c,
                    source, product, units, quality_status
                )
                SELECT id, study_area_id, 'centroid', lat, lng, obs_time_utc, retrieved_at_utc,
                    rainfall_mm, rainfall_intensity_mmh, soil_moisture_pct, temp_c,
                    source, product, units, quality_status
                FROM weather_observations_old;
                DROP TABLE weather_observations_old;
                CREATE INDEX IF NOT EXISTS idx_obs_area_time ON weather_observations(study_area_id, obs_time_utc DESC);
                """
            )

        fc_cols = {r["name"] for r in conn.execute("PRAGMA table_info(weather_forecasts)").fetchall()}
        if "sample_id" not in fc_cols:
            conn.executescript(
                """
                ALTER TABLE weather_forecasts RENAME TO weather_forecasts_old;
                CREATE TABLE weather_forecasts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_area_id TEXT NOT NULL,
                    sample_id TEXT NOT NULL DEFAULT 'centroid',
                    lat REAL NOT NULL,
                    lng REAL NOT NULL,
                    init_time_utc TEXT NOT NULL,
                    valid_time_utc TEXT NOT NULL,
                    horizon_hours INTEGER NOT NULL,
                    forecast_model TEXT NOT NULL,
                    precip_mm REAL,
                    soil_moisture_pct REAL,
                    temp_c REAL,
                    source TEXT NOT NULL,
                    retrieved_at_utc TEXT NOT NULL,
                    quality_status TEXT NOT NULL DEFAULT 'valid',
                    UNIQUE(study_area_id, sample_id, source, init_time_utc, valid_time_utc),
                    FOREIGN KEY (study_area_id) REFERENCES study_areas(id) ON DELETE CASCADE
                );
                INSERT INTO weather_forecasts (
                    id, study_area_id, sample_id, lat, lng, init_time_utc, valid_time_utc,
                    horizon_hours, forecast_model, precip_mm, soil_moisture_pct, temp_c,
                    source, retrieved_at_utc, quality_status
                )
                SELECT id, study_area_id, 'centroid', lat, lng, init_time_utc, valid_time_utc,
                    horizon_hours, forecast_model, precip_mm, soil_moisture_pct, temp_c,
                    source, retrieved_at_utc, quality_status
                FROM weather_forecasts_old;
                DROP TABLE weather_forecasts_old;
                CREATE INDEX IF NOT EXISTS idx_fc_area_valid ON weather_forecasts(study_area_id, valid_time_utc ASC);
                """
            )

        acc_cols = {r["name"] for r in conn.execute("PRAGMA table_info(rainfall_accumulations)").fetchall()}
        if "sample_id" not in acc_cols:
            conn.execute("ALTER TABLE rainfall_accumulations ADD COLUMN sample_id TEXT NOT NULL DEFAULT 'centroid'")

    def ensure_seeded(self):
        """Seed default Kodagu study area offline if DB has no study areas yet."""
        with self._lock:
            areas = self.list_study_areas()
            if areas:
                return
            kodagu = PRESET_BY_ID["kodagu"]
            geom = kodagu["geojson"]
            spatial = compute_bbox_and_centroid(geom)
            bbox = spatial["bbox"]
            centroid = spatial["centroid"]
            area_km2 = compute_polygon_area_km2(geom)
            cells, _, _, d_lat, d_lng = build_grid_cells(geom, bbox)
            elevs = synthetic_elevations(cells, kodagu["baseElev"], kodagu["reliefScale"])
            cells, dem_stats = populate_dem_slopes(cells, elevs, centroid, d_lat, d_lng)
            live_weather = {
                "current24h": 14.2,
                "soilMoisturePct": 32.8,
                "tempC": 22.4,
                "dailyLabels": ["D-3", "D-2", "D-1", "Today", "D+1", "D+2", "D+3"],
                "dailyValues": [5.4, 9.8, 12.6, 14.2, 17.5, 11.2, 7.8],
            }
            cfg = self.get_config()
            cells, computed = compute_susceptibility(
                cells, dem_stats, area_km2, live_weather, cfg["weatherMode"], cfg["weights"], cfg["thresholds"], kodagu["hotspots"]
            )
            self.save_study_area(
                area_id="kodagu",
                name=kodagu["name"],
                source="Preset",
                preset_id="kodagu",
                geojson=geom,
                bbox=bbox,
                centroid=centroid,
                area_km2=area_km2,
                dem_live=False,
                weather_live=False,
                dem_grid=cells,
                dem_stats=dem_stats,
                live_weather=live_weather,
                hotspots=kodagu["hotspots"],
                set_active=True,
                computed=computed,
                weights=cfg["weights"],
                weather_mode=cfg["weatherMode"],
            )

    def get_config(self):
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM app_config WHERE id = 1").fetchone()
            return {
                "activeStudyAreaId": row["active_study_area_id"],
                "weatherMode": row["weather_mode"],
                "weights": json.loads(row["weights_json"]),
                "thresholds": json.loads(row["thresholds_json"]),
                "updatedAt": row["updated_at"],
            }

    def update_config(self, weather_mode=None, weights=None, thresholds=None, active_study_area_id=None):
        with self._lock, self._connect() as conn:
            curr = self.get_config()
            new_mode = weather_mode if weather_mode in ("demo", "live") else curr["weatherMode"]
            new_weights = weights if weights is not None else curr["weights"]
            new_thresh = thresholds if thresholds is not None else curr["thresholds"]
            new_active = active_study_area_id if active_study_area_id is not None else curr["activeStudyAreaId"]

            conn.execute(
                """
                UPDATE app_config
                SET active_study_area_id = ?, weather_mode = ?, weights_json = ?, thresholds_json = ?, updated_at = ?
                WHERE id = 1
                """,
                (new_active, new_mode, json.dumps(new_weights), json.dumps(new_thresh), _utc_now()),
            )
        return self.get_config()

    def _row_to_study_area(self, row):
        if not row:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "source": row["source"],
            "presetId": row["preset_id"],
            "geojson": json.loads(row["geojson_json"]),
            "bbox": json.loads(row["bbox_json"]),
            "centroid": json.loads(row["centroid_json"]),
            "areaKm2": row["area_km2"],
            "demLive": bool(row["dem_live"]),
            "weatherLive": bool(row["weather_live"]),
            "demGrid": json.loads(row["dem_grid_json"]),
            "demStats": json.loads(row["dem_stats_json"]),
            "liveWeather": json.loads(row["live_weather_json"]),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def list_study_areas(self):
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, name, source, preset_id, area_km2, dem_live, weather_live, dem_stats_json, updated_at
                FROM study_areas
                ORDER BY updated_at DESC
                """
            ).fetchall()
            out = []
            for r in rows:
                stats = json.loads(r["dem_stats_json"])
                out.append({
                    "id": r["id"],
                    "name": r["name"],
                    "source": r["source"],
                    "presetId": r["preset_id"],
                    "areaKm2": r["area_km2"],
                    "demLive": bool(r["dem_live"]),
                    "weatherLive": bool(r["weather_live"]),
                    "maxSlope": stats.get("maxSlope", 0),
                    "updatedAt": r["updated_at"],
                })
            return out

    def get_study_area(self, area_id):
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM study_areas WHERE id = ?", (area_id,)).fetchone()
            return self._row_to_study_area(row)

    def save_study_area(
        self,
        *,
        area_id=None,
        name,
        source,
        preset_id=None,
        geojson,
        bbox,
        centroid,
        area_km2,
        dem_live,
        weather_live,
        dem_grid,
        dem_stats,
        live_weather,
        hotspots=None,
        set_active=True,
        computed=None,
        weights=None,
        weather_mode="demo",
    ):
        now = _utc_now()
        if not area_id:
            if preset_id:
                area_id = preset_id
            else:
                area_id = f"area-{int(time.time() * 1000)}"

        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT id FROM study_areas WHERE id = ?", (area_id,)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE study_areas
                    SET name = ?, source = ?, preset_id = ?, geojson_json = ?, bbox_json = ?, centroid_json = ?,
                        area_km2 = ?, dem_live = ?, weather_live = ?, dem_grid_json = ?, dem_stats_json = ?,
                        live_weather_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        name, source, preset_id, json.dumps(geojson), json.dumps(bbox), json.dumps(centroid),
                        int(area_km2), int(bool(dem_live)), int(bool(weather_live)),
                        json.dumps(dem_grid), json.dumps(dem_stats), json.dumps(live_weather), now, area_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO study_areas (
                        id, name, source, preset_id, geojson_json, bbox_json, centroid_json, area_km2,
                        dem_live, weather_live, dem_grid_json, dem_stats_json, live_weather_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        area_id, name, source, preset_id, json.dumps(geojson), json.dumps(bbox), json.dumps(centroid),
                        int(area_km2), int(bool(dem_live)), int(bool(weather_live)),
                        json.dumps(dem_grid), json.dumps(dem_stats), json.dumps(live_weather), now, now,
                    ),
                )

            # Seed/replace inventory only if hotspots explicitly provided & area has no existing inventory (or preset refresh)
            existing_inv_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM inventory_events WHERE study_area_id = ?", (area_id,)
            ).fetchone()["cnt"]
            if hotspots is not None and existing_inv_count == 0:
                for pt in hotspots:
                    conn.execute(
                        """
                        INSERT INTO inventory_events (study_area_id, name, region, date, lat, lng, slope, rain, severity, notes, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            area_id, pt["name"], pt["region"], pt["date"], float(pt["lat"]), float(pt["lng"]),
                            int(pt["slope"]), int(pt["rain"]), pt["severity"], pt.get("notes", ""), now,
                        ),
                    )

            if set_active:
                conn.execute(
                    "UPDATE app_config SET active_study_area_id = ?, updated_at = ? WHERE id = 1",
                    (area_id, now),
                )

            if computed and weights:
                self._record_snapshot_and_alert_conn(conn, area_id, name, weather_mode, live_weather, computed, weights)

        return self.get_study_area(area_id)

    def update_study_area_dem_grid(self, area_id: str, dem_grid: list) -> None:
        """Persist updated DEM grid cells (including Weighted Overlay susceptibility scores)."""
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE study_areas SET dem_grid_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(dem_grid), now, area_id),
            )

    def update_study_area_migration(
        self,
        area_id: str,
        *,
        dem_live: bool,
        dem_grid: list,
        dem_stats: dict,
        area_km2: int | None = None,
    ) -> dict | None:
        """Non-destructively update a migrated study area's raster grid, DEM stats, and geodesics without altering historical snapshots."""
        now = _utc_now()
        with self._lock, self._connect() as conn:
            if area_km2 is not None:
                conn.execute(
                    """
                    UPDATE study_areas
                    SET dem_live = ?, dem_grid_json = ?, dem_stats_json = ?, area_km2 = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (int(bool(dem_live)), json.dumps(dem_grid), json.dumps(dem_stats), int(area_km2), now, area_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE study_areas
                    SET dem_live = ?, dem_grid_json = ?, dem_stats_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (int(bool(dem_live)), json.dumps(dem_grid), json.dumps(dem_stats), now, area_id),
                )
        return self.get_study_area(area_id)

    def _record_snapshot_and_alert_conn(self, conn, area_id, area_name, weather_mode, live_weather, computed, weights):
        from .config import MONSOON_DEMO_RAIN

        rain_24h = MONSOON_DEMO_RAIN["current24h"] if weather_mode == "demo" else live_weather["current24h"]
        cr = compute_ahp_consistency_ratio(weights)
        now = _utc_now()
        conn.execute(
            """
            INSERT INTO analysis_snapshots (
                study_area_id, study_area_name, weather_mode, rain_24h, composite_score,
                overall_risk, high_risk_pct, cr, weights_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                area_id, area_name, weather_mode, float(rain_24h), float(computed["compositeScore"]),
                computed["overallRisk"], float(computed["highRiskPct"]), float(cr), json.dumps(weights), now,
            ),
        )
        # Keep snapshot table tidy (latest 50)
        conn.execute(
            "DELETE FROM analysis_snapshots WHERE id NOT IN (SELECT id FROM analysis_snapshots ORDER BY id DESC LIMIT 50)"
        )

        if computed["overallRisk"] in ("HIGH", "CRITICAL"):
            msg = (
                f"{computed['highRiskPct']}% of {area_name} is in High/Very High susceptibility "
                f"(24h Rain {rain_24h} mm, Risk Score {computed['compositeScore']:.2f})."
            )
            conn.execute(
                """
                INSERT INTO alert_logs (study_area_id, study_area_name, severity, rain_24h, composite_score, message, acknowledged, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (area_id, area_name, computed["overallRisk"], float(rain_24h), float(computed["compositeScore"]), msg, now),
            )
            conn.execute(
                "DELETE FROM alert_logs WHERE id NOT IN (SELECT id FROM alert_logs ORDER BY id DESC LIMIT 50)"
            )

    def record_snapshot_and_alert(self, area_id, area_name, weather_mode, live_weather, computed, weights):
        with self._lock, self._connect() as conn:
            self._record_snapshot_and_alert_conn(conn, area_id, area_name, weather_mode, live_weather, computed, weights)

    def delete_study_area(self, area_id):
        with self._lock, self._connect() as conn:
            cfg = self.get_config()
            if cfg["activeStudyAreaId"] == area_id:
                return False, "Cannot delete the currently active study area."
            cur = conn.execute("DELETE FROM study_areas WHERE id = ?", (area_id,))
            if cur.rowcount == 0:
                return False, "Study area not found."
            return True, "Deleted."

    def list_inventory(self, study_area_id):
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, study_area_id, name, region, date, lat, lng, slope, rain, severity, notes, created_at
                FROM inventory_events
                WHERE study_area_id = ?
                ORDER BY id DESC
                """,
                (study_area_id,),
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "studyAreaId": r["study_area_id"],
                    "name": r["name"],
                    "region": r["region"],
                    "date": r["date"],
                    "lat": r["lat"],
                    "lng": r["lng"],
                    "slope": r["slope"],
                    "rain": r["rain"],
                    "severity": r["severity"],
                    "notes": r["notes"] or "",
                    "createdAt": r["created_at"],
                }
                for r in rows
            ]


    def add_inventory_event(self, study_area_id, payload):
        now = _utc_now()
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO inventory_events (study_area_id, name, region, date, lat, lng, slope, rain, severity, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    study_area_id,
                    str(payload["name"]).strip(),
                    str(payload.get("region") or "Field Survey").strip(),
                    str(payload.get("date") or today_str),
                    float(payload["lat"]),
                    float(payload["lng"]),
                    round(float(payload["slope"])),
                    round(float(payload["rain"])),
                    str(payload.get("severity") or "High"),
                    str(payload.get("notes") or "").strip(),
                    now,
                ),
            )
            new_id = cur.lastrowid
            row = conn.execute("SELECT * FROM inventory_events WHERE id = ?", (new_id,)).fetchone()
            return {
                "id": row["id"],
                "studyAreaId": row["study_area_id"],
                "name": row["name"],
                "region": row["region"],
                "date": row["date"],
                "lat": row["lat"],
                "lng": row["lng"],
                "slope": row["slope"],
                "rain": row["rain"],
                "severity": row["severity"],
                "notes": row["notes"] or "",
                "createdAt": row["created_at"],
            }

    def update_inventory_event(self, event_id, payload):
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM inventory_events WHERE id = ?", (event_id,)).fetchone()
            if not row:
                return None
            conn.execute(
                """
                UPDATE inventory_events
                SET name = ?, region = ?, date = ?, lat = ?, lng = ?, slope = ?, rain = ?, severity = ?, notes = ?
                WHERE id = ?
                """,
                (
                    str(payload.get("name", row["name"])).strip(),
                    str(payload.get("region", row["region"])).strip(),
                    str(payload.get("date", row["date"])),
                    float(payload.get("lat", row["lat"])),
                    float(payload.get("lng", row["lng"])),
                    round(float(payload.get("slope", row["slope"]))),
                    round(float(payload.get("rain", row["rain"]))),
                    str(payload.get("severity", row["severity"])),
                    str(payload.get("notes", row["notes"] or "")).strip(),
                    event_id,
                ),
            )
            updated = conn.execute("SELECT * FROM inventory_events WHERE id = ?", (event_id,)).fetchone()
            return {
                "id": updated["id"],
                "studyAreaId": updated["study_area_id"],
                "name": updated["name"],
                "region": updated["region"],
                "date": updated["date"],
                "lat": updated["lat"],
                "lng": updated["lng"],
                "slope": updated["slope"],
                "rain": updated["rain"],
                "severity": updated["severity"],
                "notes": updated["notes"] or "",
                "createdAt": updated["created_at"],
            }

    def delete_inventory_event(self, event_id):
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM inventory_events WHERE id = ?", (event_id,))
            return cur.rowcount > 0

    def list_snapshots(self, limit=15):
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM analysis_snapshots ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "studyAreaId": r["study_area_id"],
                    "studyAreaName": r["study_area_name"],
                    "weatherMode": r["weather_mode"],
                    "rain24h": r["rain_24h"],
                    "compositeScore": r["composite_score"],
                    "overallRisk": r["overall_risk"],
                    "highRiskPct": r["high_risk_pct"],
                    "cr": r["cr"],
                    "weights": json.loads(r["weights_json"]),
                    "createdAt": r["created_at"],
                }
                for r in rows
            ]


    def list_alerts(self, limit=15):
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM alert_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "studyAreaId": r["study_area_id"],
                    "studyAreaName": r["study_area_name"],
                    "severity": r["severity"],
                    "rain24h": r["rain_24h"],
                    "compositeScore": r["composite_score"],
                    "message": r["message"],
                    "acknowledged": bool(r["acknowledged"]),
                    "createdAt": r["created_at"],
                }
                for r in rows
            ]


    def acknowledge_alert(self, alert_id):
        with self._lock, self._connect() as conn:
            cur = conn.execute("UPDATE alert_logs SET acknowledged = 1 WHERE id = ?", (alert_id,))
            cur2 = conn.execute("UPDATE alert_events SET acknowledged = 1, updated_at = ? WHERE id = ?", (_utc_now(), alert_id))
            return (cur.rowcount > 0) or (cur2.rowcount > 0)

    # ------------------------------------------------------------------
    # Dynamic System Persistence (Observations, Forecasts, Risk, Alerts)
    # ------------------------------------------------------------------

    def get_active_dynamic_model_config(self):
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM risk_model_configs WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not row:
                return dict(DEFAULT_DYNAMIC_MODEL_CONFIG)
            cfg = json.loads(row["config_json"])
            cfg["model_name"] = row["model_name"]
            cfg["model_version"] = row["model_version"]
            cfg["calibrated"] = bool(row["calibrated"])
            cfg["created_at"] = row["created_at"]
            return cfg

    def save_dynamic_model_config(self, config_dict):
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE risk_model_configs SET is_active = 0")
            existing = conn.execute(
                "SELECT id FROM risk_model_configs WHERE model_name = ? AND model_version = ?",
                (config_dict["model_name"], config_dict["model_version"]),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE risk_model_configs
                    SET calibrated = ?, config_json = ?, is_active = 1, created_at = ?
                    WHERE id = ?
                    """,
                    (int(bool(config_dict.get("calibrated", False))), json.dumps(config_dict), now, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO risk_model_configs (model_name, model_version, calibrated, config_json, is_active, created_at)
                    VALUES (?, ?, ?, ?, 1, ?)
                    """,
                    (
                        config_dict["model_name"],
                        config_dict["model_version"],
                        int(bool(config_dict.get("calibrated", False))),
                        json.dumps(config_dict),
                        now,
                    ),
                )
        return self.get_active_dynamic_model_config()

    def upsert_weather_observations(self, study_area_id, observations, sample_id="centroid"):
        if not observations:
            return 0
        with self._lock, self._connect() as conn:
            for obs in observations:
                sid = obs.get("sample_id") or sample_id
                conn.execute(
                    """
                    INSERT INTO weather_observations (
                        study_area_id, sample_id, lat, lng, obs_time_utc, retrieved_at_utc,
                        rainfall_mm, rainfall_intensity_mmh, soil_moisture_pct, temp_c,
                        source, product, units, quality_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(study_area_id, sample_id, source, obs_time_utc) DO UPDATE SET
                        retrieved_at_utc = excluded.retrieved_at_utc,
                        rainfall_mm = excluded.rainfall_mm,
                        rainfall_intensity_mmh = excluded.rainfall_intensity_mmh,
                        soil_moisture_pct = excluded.soil_moisture_pct,
                        temp_c = excluded.temp_c,
                        product = excluded.product,
                        quality_status = excluded.quality_status
                    """,
                    (
                        study_area_id,
                        sid,
                        float(obs["lat"]),
                        float(obs["lng"]),
                        obs["obs_time_utc"],
                        obs["retrieved_at_utc"],
                        obs.get("rainfall_mm"),
                        obs.get("rainfall_intensity_mmh"),
                        obs.get("soil_moisture_pct"),
                        obs.get("temp_c"),
                        obs["source"],
                        obs.get("product", "hourly"),
                        obs.get("units", "mm,%,C"),
                        obs.get("quality_status", "valid"),
                    ),
                )
            return len(observations)

    def list_weather_observations(self, study_area_id, limit=168, offset=0, sample_id=None):
        with self._lock, self._connect() as conn:
            if sample_id is not None:
                rows = conn.execute(
                    """
                    SELECT * FROM weather_observations
                    WHERE study_area_id = ? AND sample_id = ?
                    ORDER BY obs_time_utc DESC
                    LIMIT ? OFFSET ?
                    """,
                    (study_area_id, sample_id, limit, offset),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM weather_observations
                    WHERE study_area_id = ?
                    ORDER BY obs_time_utc DESC
                    LIMIT ? OFFSET ?
                    """,
                    (study_area_id, limit, offset),
                ).fetchall()
            return [dict(r) for r in rows]

    def upsert_weather_forecasts(self, study_area_id, forecasts, sample_id="centroid"):
        if not forecasts:
            return 0
        with self._lock, self._connect() as conn:
            for fc in forecasts:
                sid = fc.get("sample_id") or sample_id
                conn.execute(
                    """
                    INSERT INTO weather_forecasts (
                        study_area_id, sample_id, lat, lng, init_time_utc, valid_time_utc,
                        horizon_hours, forecast_model, precip_mm, soil_moisture_pct, temp_c,
                        source, retrieved_at_utc, quality_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(study_area_id, sample_id, source, init_time_utc, valid_time_utc) DO UPDATE SET
                        horizon_hours = excluded.horizon_hours,
                        precip_mm = excluded.precip_mm,
                        soil_moisture_pct = excluded.soil_moisture_pct,
                        temp_c = excluded.temp_c,
                        retrieved_at_utc = excluded.retrieved_at_utc,
                        quality_status = excluded.quality_status
                    """,
                    (
                        study_area_id,
                        sid,
                        float(fc["lat"]),
                        float(fc["lng"]),
                        fc["init_time_utc"],
                        fc["valid_time_utc"],
                        int(fc["horizon_hours"]),
                        fc["forecast_model"],
                        fc.get("precip_mm"),
                        fc.get("soil_moisture_pct"),
                        fc.get("temp_c"),
                        fc["source"],
                        fc["retrieved_at_utc"],
                        fc.get("quality_status", "valid"),
                    ),
                )
            return len(forecasts)

    def get_latest_forecasts(self, study_area_id, sample_id=None):
        with self._lock, self._connect() as conn:
            latest = conn.execute(
                "SELECT init_time_utc FROM weather_forecasts WHERE study_area_id = ? ORDER BY retrieved_at_utc DESC, init_time_utc DESC LIMIT 1",
                (study_area_id,),
            ).fetchone()
            if not latest:
                return []
            if sample_id is not None:
                rows = conn.execute(
                    """
                    SELECT * FROM weather_forecasts
                    WHERE study_area_id = ? AND init_time_utc = ? AND sample_id = ?
                    ORDER BY valid_time_utc ASC
                    """,
                    (study_area_id, latest["init_time_utc"], sample_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM weather_forecasts
                    WHERE study_area_id = ? AND init_time_utc = ?
                    ORDER BY valid_time_utc ASC
                    """,
                    (study_area_id, latest["init_time_utc"]),
                ).fetchall()
            return [dict(r) for r in rows]

    def save_rainfall_accumulation(self, study_area_id, acc, sample_id="centroid"):
        sid = acc.get("sample_id") or sample_id
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO rainfall_accumulations (
                    study_area_id, sample_id, computed_at_utc, ref_time_utc, source,
                    acc_1h_mm, acc_3h_mm, acc_6h_mm, acc_12h_mm, acc_24h_mm,
                    acc_48h_mm, acc_72h_mm, acc_7d_mm, acc_15d_mm,
                    peak_intensity_mmh, completeness_ratio, is_complete
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    study_area_id,
                    sid,
                    acc["computed_at_utc"],
                    acc["ref_time_utc"],
                    acc["source"],
                    acc.get("acc_1h_mm"),
                    acc.get("acc_3h_mm"),
                    acc.get("acc_6h_mm"),
                    acc.get("acc_12h_mm"),
                    acc.get("acc_24h_mm"),
                    acc.get("acc_48h_mm"),
                    acc.get("acc_72h_mm"),
                    acc.get("acc_7d_mm"),
                    acc.get("acc_15d_mm"),
                    acc.get("peak_intensity_mmh"),
                    float(acc["completeness_ratio"]),
                    int(bool(acc["is_complete"])),
                ),
            )
            conn.execute(
                """
                DELETE FROM rainfall_accumulations
                WHERE study_area_id = ? AND id NOT IN (
                    SELECT id FROM rainfall_accumulations WHERE study_area_id = ? ORDER BY id DESC LIMIT 100
                )
                """,
                (study_area_id, study_area_id),
            )

    def get_latest_rainfall_accumulation(self, study_area_id):
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM rainfall_accumulations WHERE study_area_id = ? ORDER BY id DESC LIMIT 1",
                (study_area_id,),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["is_complete"] = bool(d["is_complete"])
            return d

    def save_dynamic_risk_snapshot(self, snap):
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO dynamic_risk_snapshots (
                    study_area_id, study_area_name, horizon_hours, valid_time_utc, init_time_utc,
                    static_score_mean, trigger_score, hazard_score, risk_class,
                    data_confidence, confidence_category, is_stale, data_age_minutes,
                    source_name, model_version, factors_json, cells_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snap["study_area_id"],
                    snap["study_area_name"],
                    int(snap["horizon_hours"]),
                    snap["valid_time_utc"],
                    snap.get("init_time_utc"),
                    float(snap["static_score_mean"]),
                    float(snap["trigger_score"]),
                    float(snap["hazard_score"]),
                    snap["risk_class"],
                    float(snap["data_confidence"]),
                    snap["confidence_category"],
                    int(bool(snap["is_stale"])),
                    snap.get("data_age_minutes"),
                    snap["source_name"],
                    snap["model_version"],
                    json.dumps(snap["factors"]),
                    json.dumps(snap["cells"]),
                    now,
                ),
            )
            conn.execute(
                """
                DELETE FROM dynamic_risk_snapshots
                WHERE study_area_id = ? AND horizon_hours = ? AND id NOT IN (
                    SELECT id FROM dynamic_risk_snapshots
                    WHERE study_area_id = ? AND horizon_hours = ?
                    ORDER BY id DESC LIMIT 30
                )
                """,
                (snap["study_area_id"], int(snap["horizon_hours"]), snap["study_area_id"], int(snap["horizon_hours"])),
            )

    def get_latest_dynamic_risk(self, study_area_id, horizon_hours=0):
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM dynamic_risk_snapshots
                WHERE study_area_id = ? AND horizon_hours = ?
                ORDER BY id DESC LIMIT 1
                """,
                (study_area_id, int(horizon_hours)),
            ).fetchone()
            if not row:
                return None
            return self._row_to_dynamic_snapshot(row)

    def list_dynamic_risk_timeline(self, study_area_id, limit=30, offset=0):
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM dynamic_risk_snapshots
                WHERE study_area_id = ? AND horizon_hours = 0
                ORDER BY id DESC LIMIT ? OFFSET ?
                """,
                (study_area_id, limit, offset),
            ).fetchall()
            return [self._row_to_dynamic_snapshot(r, include_cells=False) for r in rows]

    def list_latest_dynamic_regions(self):
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT d.* FROM dynamic_risk_snapshots d
                INNER JOIN (
                    SELECT study_area_id, horizon_hours, MAX(id) AS max_id
                    FROM dynamic_risk_snapshots
                    WHERE horizon_hours IN (0, 24)
                    GROUP BY study_area_id, horizon_hours
                ) m ON d.id = m.max_id
                ORDER BY d.hazard_score DESC
                """
            ).fetchall()
            return [self._row_to_dynamic_snapshot(r, include_cells=False) for r in rows]

    def _row_to_dynamic_snapshot(self, r, include_cells=True):
        out = {
            "id": r["id"],
            "studyAreaId": r["study_area_id"],
            "studyAreaName": r["study_area_name"],
            "horizonHours": r["horizon_hours"],
            "validTimeUtc": r["valid_time_utc"],
            "initTimeUtc": r["init_time_utc"],
            "staticScoreMean": r["static_score_mean"],
            "triggerScore": r["trigger_score"],
            "hazardScore": r["hazard_score"],
            "riskClass": r["risk_class"],
            "dataConfidence": r["data_confidence"],
            "confidenceCategory": r["confidence_category"],
            "isStale": bool(r["is_stale"]),
            "dataAgeMinutes": r["data_age_minutes"],
            "sourceName": r["source_name"],
            "modelVersion": r["model_version"],
            "factors": json.loads(r["factors_json"]),
            "createdAt": r["created_at"],
        }
        if include_cells:
            out["cells"] = json.loads(r["cells_json"])
        return out

    def get_active_alert_by_dedup(self, dedup_key):
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM alert_events
                WHERE dedup_key = ? AND state != 'Resolved'
                ORDER BY id DESC LIMIT 1
                """,
                (dedup_key,),
            ).fetchone()
            return self._row_to_alert_event(row) if row else None

    def upsert_alert_event(self, event):
        now = _utc_now()
        with self._lock, self._connect() as conn:
            if event.get("id"):
                conn.execute(
                    """
                    UPDATE alert_events
                    SET state = ?, previous_state = ?, hazard_score = ?,
                        rain_24h_mm = ?, rain_72h_mm = ?, forecast_rain_mm = ?,
                        data_confidence = ?, trigger_factors_json = ?,
                        source_timestamp_utc = ?, model_version = ?,
                        updated_at = ?, resolved_at = ?
                    WHERE id = ?
                    """,
                    (
                        event["state"],
                        event.get("previous_state"),
                        float(event["hazard_score"]),
                        event.get("rain_24h_mm"),
                        event.get("rain_72h_mm"),
                        event.get("forecast_rain_mm"),
                        float(event["data_confidence"]),
                        json.dumps(event["trigger_factors"]),
                        event.get("source_timestamp_utc"),
                        event["model_version"],
                        now,
                        event.get("resolved_at"),
                        event["id"],
                    ),
                )
                row = conn.execute("SELECT * FROM alert_events WHERE id = ?", (event["id"],)).fetchone()
            else:
                cur = conn.execute(
                    """
                    INSERT INTO alert_events (
                        study_area_id, study_area_name, horizon_hours, dedup_key,
                        state, previous_state, hazard_score, rain_24h_mm, rain_72h_mm,
                        forecast_rain_mm, data_confidence, trigger_factors_json,
                        source_timestamp_utc, model_version, acknowledged, created_at, updated_at, resolved_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                    """,
                    (
                        event["study_area_id"],
                        event["study_area_name"],
                        int(event.get("horizon_hours", 0)),
                        event["dedup_key"],
                        event["state"],
                        event.get("previous_state"),
                        float(event["hazard_score"]),
                        event.get("rain_24h_mm"),
                        event.get("rain_72h_mm"),
                        event.get("forecast_rain_mm"),
                        float(event["data_confidence"]),
                        json.dumps(event["trigger_factors"]),
                        event.get("source_timestamp_utc"),
                        event["model_version"],
                        now,
                        now,
                        event.get("resolved_at"),
                    ),
                )
                row = conn.execute("SELECT * FROM alert_events WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self._row_to_alert_event(row)

    def list_alert_events(self, limit=30, offset=0, state_filter=None):
        with self._lock, self._connect() as conn:
            if state_filter:
                rows = conn.execute(
                    "SELECT * FROM alert_events WHERE state = ? ORDER BY id DESC LIMIT ? OFFSET ?",
                    (state_filter, limit, offset),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM alert_events ORDER BY id DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
            return [self._row_to_alert_event(r) for r in rows]

    def get_alert_event(self, alert_id):
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM alert_events WHERE id = ?", (alert_id,)).fetchone()
            return self._row_to_alert_event(row) if row else None

    def _row_to_alert_event(self, r):
        return {
            "id": r["id"],
            "studyAreaId": r["study_area_id"],
            "studyAreaName": r["study_area_name"],
            "horizonHours": r["horizon_hours"],
            "dedupKey": r["dedup_key"],
            "state": r["state"],
            "previousState": r["previous_state"],
            "hazardScore": r["hazard_score"],
            "rain24hMm": r["rain_24h_mm"],
            "rain72hMm": r["rain_72h_mm"],
            "forecastRainMm": r["forecast_rain_mm"],
            "dataConfidence": r["data_confidence"],
            "triggerFactors": json.loads(r["trigger_factors_json"]),
            "sourceTimestampUtc": r["source_timestamp_utc"],
            "modelVersion": r["model_version"],
            "acknowledged": bool(r["acknowledged"]),
            "createdAt": r["created_at"],
            "updatedAt": r["updated_at"],
            "resolvedAt": r["resolved_at"],
        }

    def update_data_source_status(
        self,
        provider_name,
        status,
        *,
        success=False,
        latency_ms=None,
        last_error="",
        metadata=None,
    ):
        now = _utc_now()
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM data_source_status WHERE provider_name = ?", (provider_name,)
            ).fetchone()
            if existing:
                failures = 0 if success else (existing["consecutive_failures"] + 1)
                last_success = now if success else existing["last_success_utc"]
                conn.execute(
                    """
                    UPDATE data_source_status
                    SET status = ?, last_attempt_utc = ?, last_success_utc = ?,
                        consecutive_failures = ?, latency_ms = ?, last_error = ?, metadata_json = ?
                    WHERE provider_name = ?
                    """,
                    (
                        status,
                        now,
                        last_success,
                        failures,
                        latency_ms,
                        last_error,
                        json.dumps(metadata or {}),
                        provider_name,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO data_source_status (
                        provider_name, status, last_attempt_utc, last_success_utc,
                        consecutive_failures, latency_ms, last_error, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        provider_name,
                        status,
                        now,
                        now if success else None,
                        0 if success else 1,
                        latency_ms,
                        last_error,
                        json.dumps(metadata or {}),
                    ),
                )

    def list_data_source_status(self):
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM data_source_status ORDER BY provider_name ASC").fetchall()
            return [
                {
                    "providerName": r["provider_name"],
                    "status": r["status"],
                    "lastAttemptUtc": r["last_attempt_utc"],
                    "lastSuccessUtc": r["last_success_utc"],
                    "consecutiveFailures": r["consecutive_failures"],
                    "latencyMs": r["latency_ms"],
                    "lastError": r["last_error"],
                    "metadata": json.loads(r["metadata_json"] or "{}"),
                }
                for r in rows
            ]

    def get_active_ahp_model_config(self):
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM ahp_model_configs WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not row:
                ahp_res = compute_ahp(DEFAULT_CRITERIA_KEYS, DEFAULT_PAIRWISE_MATRIX)
                return {
                    "modelVersion": "ahp-wo-1.0.0",
                    "criteria": DEFAULT_STATIC_CRITERIA,
                    "pairwiseMatrix": ahp_res["matrix"],
                    "weights": ahp_res["weights"],
                    "ci": ahp_res["ci"],
                    "cr": ahp_res["cr"],
                    "crThreshold": ahp_res["crThreshold"],
                    "isConsistent": ahp_res["isConsistent"],
                    "overrideUsed": ahp_res["overrideUsed"],
                    "standardizationVersion": STANDARDIZATION_VERSION,
                    "weightedOverlayMethod": WEIGHTED_OVERLAY_METHOD,
                    "calibrated": False,
                    "createdAt": _utc_now(),
                }
            return {
                "modelVersion": row["model_version"],
                "criteria": json.loads(row["criteria_json"]),
                "pairwiseMatrix": json.loads(row["pairwise_matrix_json"]),
                "weights": json.loads(row["weights_json"]),
                "ci": row["ci"],
                "cr": row["cr"],
                "crThreshold": row["cr_threshold"],
                "isConsistent": bool(row["is_consistent"]),
                "overrideUsed": bool(row["override_used"]),
                "standardizationVersion": row["standardization_version"],
                "weightedOverlayMethod": row["weighted_overlay_method"],
                "calibrated": bool(row["calibrated"]),
                "createdAt": row["created_at"],
            }

    def save_ahp_model_config(self, cfg_dict):
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE ahp_model_configs SET is_active = 0")
            ver = cfg_dict.get("modelVersion")
            if not ver:
                cnt = conn.execute("SELECT COUNT(*) AS c FROM ahp_model_configs").fetchone()["c"]
                ver = f"ahp-wo-1.0.{cnt}"
            conn.execute(
                """
                INSERT INTO ahp_model_configs (
                    model_version, criteria_json, pairwise_matrix_json, weights_json,
                    ci, cr, cr_threshold, is_consistent, override_used,
                    standardization_version, weighted_overlay_method, calibrated, is_active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?)
                """,
                (
                    ver,
                    json.dumps(cfg_dict["criteria"]),
                    json.dumps(cfg_dict["pairwiseMatrix"]),
                    json.dumps(cfg_dict["weights"]),
                    float(cfg_dict["ci"]),
                    float(cfg_dict["cr"]),
                    float(cfg_dict.get("crThreshold", 0.10)),
                    int(bool(cfg_dict.get("isConsistent", True))),
                    int(bool(cfg_dict.get("overrideUsed", False))),
                    cfg_dict.get("standardizationVersion", STANDARDIZATION_VERSION),
                    cfg_dict.get("weightedOverlayMethod", WEIGHTED_OVERLAY_METHOD),
                    now,
                ),
            )
        return self.get_active_ahp_model_config()

    def get_exposure_features(self, area_id: str):
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT source, features_json, updated_at FROM exposure_features WHERE study_area_id = ?",
                (area_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "source": row["source"],
                "features": json.loads(row["features_json"]),
                "updatedAt": row["updated_at"],
            }

    def save_exposure_features(self, area_id: str, source: str, features: list):
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO exposure_features (study_area_id, source, features_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(study_area_id) DO UPDATE SET
                    source = excluded.source,
                    features_json = excluded.features_json,
                    updated_at = excluded.updated_at
                """,
                (area_id, source, json.dumps(features), now),
            )
        return self.get_exposure_features(area_id)
