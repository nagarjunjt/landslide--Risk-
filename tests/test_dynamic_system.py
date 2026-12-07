"""Comprehensive unit & API tests for the dynamic landslide risk & forecasting system."""

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.alert_engine import AlertEngine
from backend.data_providers import ProviderRegistry
from backend.data_providers.base import BaseWeatherProvider, ProviderResult, WeatherForecast, WeatherObservation
from backend.data_providers.imd import ImdProvider
from backend.data_providers.nasa_imerg import NasaImergProvider
from backend.data_providers.open_meteo import OpenMeteoProvider
from backend.db import GeoRiskDatabase
from backend.dynamic_risk_engine import (
    compute_data_confidence,
    compute_dynamic_risk_for_study_area,
    select_weather_sample_points,
)
from backend.presets import PRESET_BY_ID
from backend.rainfall_engine import compute_rainfall_accumulations, evaluate_rainfall_thresholds
from backend.scheduler import BackgroundRefreshManager, DynamicPipelineRunner
from backend.server import create_app


class MockWeatherProvider(BaseWeatherProvider):
    name = "open_meteo"

    def __init__(self, rain_mmh=4.0, fc_mmh=6.0, fail=False):
        self.rain_mmh = rain_mmh
        self.fc_mmh = fc_mmh
        self.fail = fail

    def fetch(self, lat: float, lng: float, past_days: int = 15, forecast_days: int = 3) -> ProviderResult:
        if self.fail:
            return ProviderResult(provider_name=self.name, ok=False, status="timeout", error="Simulated timeout")
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        ret = now.isoformat(timespec="seconds")
        obs = []
        for h in range(72, 0, -1):
            t = (now - timedelta(hours=h)).isoformat(timespec="seconds")
            obs.append(
                WeatherObservation(
                    lat=lat,
                    lng=lng,
                    obs_time_utc=t,
                    retrieved_at_utc=ret,
                    rainfall_mm=self.rain_mmh,
                    rainfall_intensity_mmh=self.rain_mmh,
                    soil_moisture_pct=42.0,
                    temp_c=21.0,
                    source=self.name,
                    product="mock_hourly",
                )
            )
        fcs = []
        for h in range(1, 49):
            t = (now + timedelta(hours=h)).isoformat(timespec="seconds")
            fcs.append(
                WeatherForecast(
                    lat=lat,
                    lng=lng,
                    init_time_utc=ret,
                    valid_time_utc=t,
                    horizon_hours=h,
                    forecast_model="mock_model",
                    precip_mm=self.fc_mmh,
                    soil_moisture_pct=46.0,
                    temp_c=20.5,
                    source=self.name,
                    retrieved_at_utc=ret,
                )
            )
        return ProviderResult(provider_name=self.name, ok=True, status="ok", observations=obs, forecasts=fcs, latency_ms=12)


class DynamicSystemUnitTests(unittest.TestCase):
    def test_open_meteo_parser_missing_values_and_split(self):
        prov = OpenMeteoProvider()
        now = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)
        payload = {
            "hourly": {
                "time": ["2026-07-15T10:00", "2026-07-15T11:00", "2026-07-15T12:00", "2026-07-15T18:00"],
                "precipitation": [5.0, None, 2.5, 8.0],
                "soil_moisture_0_to_7cm": [0.40, None, 0.42, 0.45],
                "temperature_2m": [21.0, 21.5, 22.0, 20.0],
            }
        }
        res = prov.parse_response(12.35, 75.73, payload, now_utc=now)
        self.assertTrue(res.ok)
        self.assertEqual(len(res.observations), 3)
        self.assertEqual(len(res.forecasts), 1)
        # Missing precipitation must remain None, never 0.0
        self.assertIsNone(res.observations[1].rainfall_mm)
        self.assertEqual(res.observations[1].quality_status, "missing_precip")
        self.assertEqual(res.forecasts[0].horizon_hours, 6)

    def test_nasa_and_imd_do_not_fabricate(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEORISK_NASA_EARTHDATA_TOKEN", None)
            nasa = NasaImergProvider().fetch(12.35, 75.73)
            self.assertFalse(nasa.ok)
            self.assertEqual(nasa.status, "auth_required")
            self.assertEqual(nasa.observations, [])

        imd = ImdProvider().fetch(12.35, 75.73)
        self.assertFalse(imd.ok)
        self.assertEqual(imd.status, "unavailable")
        self.assertEqual(imd.forecasts, [])

    def test_rainfall_accumulation_dedup_order_and_missing(self):
        ref = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)
        obs = [
            # Out of order + duplicate timestamp (newer retrieval should win)
            {"obs_time_utc": "2026-07-15T11:00:00+00:00", "retrieved_at_utc": "2026-07-15T11:05:00+00:00", "rainfall_mm": 1.0, "source": "open_meteo"},
            {"obs_time_utc": "2026-07-15T12:00:00+00:00", "retrieved_at_utc": "2026-07-15T12:05:00+00:00", "rainfall_mm": 10.0, "source": "open_meteo"},
            {"obs_time_utc": "2026-07-15T11:00:00+00:00", "retrieved_at_utc": "2026-07-15T12:05:00+00:00", "rainfall_mm": 4.0, "source": "open_meteo"},
            {"obs_time_utc": "2026-07-15T09:00:00+00:00", "retrieved_at_utc": "2026-07-15T12:05:00+00:00", "rainfall_mm": None, "source": "open_meteo"},
        ]
        acc = compute_rainfall_accumulations(obs, ref_time_utc=ref)
        self.assertEqual(acc["acc_1h_mm"], 10.0)
        self.assertEqual(acc["acc_3h_mm"], 14.0)
        # Only 2 valid hours in 72h -> incomplete
        self.assertFalse(acc["is_complete"])
        self.assertLess(acc["completeness_ratio"], 0.1)

        th = evaluate_rainfall_thresholds(acc, region_name="Kodagu")
        self.assertTrue(th["evaluated"])
        self.assertFalse(th["calibrated"])

    def test_dynamic_risk_determinism_and_confidence(self):
        conf_fresh, cat_fresh, stale_fresh = compute_data_confidence(
            age_minutes=30, completeness_ratio=1.0, has_soil_moisture=True, horizon_hours=0, model_config={}
        )
        conf_stale, _, stale_flag = compute_data_confidence(
            age_minutes=300, completeness_ratio=0.4, has_soil_moisture=False, horizon_hours=48, model_config={}
        )
        self.assertEqual(cat_fresh, "High")
        self.assertFalse(stale_fresh)
        self.assertTrue(stale_flag)
        self.assertGreater(conf_fresh, conf_stale)

        # Missing rainfall produces no fabricated dynamic risk snapshots
        snaps_empty = compute_dynamic_risk_for_study_area(
            study_area={"id": "x", "name": "X", "demGrid": [{"id": 0, "row": 0, "col": 0, "lat": 12.0, "lng": 75.0, "bounds": [[11.9, 74.9], [12.1, 75.1]], "lsi": 3.5, "inside": True}]},
            observations=[],
            forecasts=[],
            accumulations=None,
        )
        self.assertEqual(snaps_empty, [])

    def test_alert_deduplication_hysteresis_and_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = GeoRiskDatabase(db_path=Path(tmp) / "alert_test.db")
            db.ensure_seeded()
            engine = AlertEngine(db)
            base_snap = {
                "study_area_id": "kodagu",
                "study_area_name": "Kodagu",
                "horizon_hours": 0,
                "hazard_score": 0.72,
                "trigger_score": 0.80,
                "static_score_mean": 0.75,
                "data_confidence": 0.9,
                "valid_time_utc": "2026-07-15T12:00:00+00:00",
                "model_version": "1.0.0",
                "factors": {"rain24hMm": 90.0, "rain72hMm": 180.0},
            }
            ev1 = engine.evaluate_snapshot(base_snap)
            self.assertEqual(ev1["state"], "Warning")

            # Small score change within same state -> deduplicated (same id, no duplicate row)
            snap2 = dict(base_snap, hazard_score=0.73)
            ev2 = engine.evaluate_snapshot(snap2)
            self.assertEqual(ev2["id"], ev1["id"])
            self.assertEqual(len(db.list_alert_events()), 1)

            # Hysteresis: 0.63 is below 0.65 but >= 0.65 - 0.04 = 0.61 -> stays Warning
            snap_hyst = dict(base_snap, hazard_score=0.63)
            ev_hyst = engine.evaluate_snapshot(snap_hyst)
            self.assertEqual(ev_hyst["state"], "Warning")

            # Drop well below Watch threshold -> Resolved
            snap_low = dict(base_snap, hazard_score=0.20)
            ev_res = engine.evaluate_snapshot(snap_low)
            self.assertEqual(ev_res["state"], "Resolved")

    def test_audit_scenarios_a_b_c_e_and_spatial_idw(self):
        now = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)
        ret = now.isoformat(timespec="seconds")
        area = {
            "id": "audit_area",
            "name": "Audit Area",
            "areaKm2": 2000,
            "centroid": [12.35, 75.73],
            "demGrid": [
                {"id": 0, "row": 0, "col": 0, "lat": 12.6, "lng": 75.5, "bounds": [[12.5, 75.4], [12.7, 75.6]], "lsi": 4.6, "inside": True},
                {"id": 1, "row": 0, "col": 1, "lat": 12.1, "lng": 75.9, "bounds": [[12.0, 75.8], [12.2, 76.0]], "lsi": 1.6, "inside": True},
            ],
        }

        # Scenario A: No rainfall & dry soil -> H(x,t) = 0.0 (Very Low) even for high S(x)
        dry_obs = [
            {
                "sample_id": "centroid",
                "lat": 12.35,
                "lng": 75.73,
                "obs_time_utc": (now - timedelta(hours=h)).isoformat(timespec="seconds"),
                "retrieved_at_utc": ret,
                "rainfall_mm": 0.0,
                "soil_moisture_pct": 10.0,
                "source": "open_meteo",
            }
            for h in range(72)
        ]
        snaps_dry = compute_dynamic_risk_for_study_area(study_area=area, observations=dry_obs, forecasts=[], now_utc=now)
        self.assertEqual(len(snaps_dry), 1)
        self.assertEqual(snaps_dry[0]["hazard_score"], 0.0)
        self.assertEqual(snaps_dry[0]["risk_class"], "Very Low")

        # Scenario B & C + Multi-point spatial IDW: heavy rain at NW (cell 0, high S), light rain at SE (cell 1, low S)
        spatial_obs = []
        for h in range(24):
            ts = (now - timedelta(hours=h)).isoformat(timespec="seconds")
            spatial_obs.append({"sample_id": "nw", "lat": 12.6, "lng": 75.5, "obs_time_utc": ts, "retrieved_at_utc": ret, "rainfall_mm": 5.0, "soil_moisture_pct": 48.0, "source": "open_meteo"})
            spatial_obs.append({"sample_id": "se", "lat": 12.1, "lng": 75.9, "obs_time_utc": ts, "retrieved_at_utc": ret, "rainfall_mm": 0.2, "soil_moisture_pct": 20.0, "source": "open_meteo"})

        # Scenario E: Forecast +48h (5mm/h for hours 1..48 -> 24h ending at +48h is 120mm, NOT 240mm)
        spatial_fc = []
        for h in range(1, 49):
            vts = (now + timedelta(hours=h)).isoformat(timespec="seconds")
            spatial_fc.append({"sample_id": "nw", "lat": 12.6, "lng": 75.5, "init_time_utc": ret, "valid_time_utc": vts, "horizon_hours": h, "precip_mm": 5.0, "soil_moisture_pct": 50.0, "source": "open_meteo"})
            spatial_fc.append({"sample_id": "se", "lat": 12.1, "lng": 75.9, "init_time_utc": ret, "valid_time_utc": vts, "horizon_hours": h, "precip_mm": 0.5, "soil_moisture_pct": 22.0, "source": "open_meteo"})

        snaps_wet = compute_dynamic_risk_for_study_area(study_area=area, observations=spatial_obs, forecasts=spatial_fc, now_utc=now)
        cur = next(s for s in snaps_wet if s["horizon_hours"] == 0)
        fc48 = next(s for s in snaps_wet if s["horizon_hours"] == 48)
        self.assertEqual(cur["factors"]["spatialSampling"]["mode"], "multi_point_idw")
        # Cell 0 (high S, heavy rain) >> Cell 1 (low S, light rain)
        self.assertGreater(cur["cells"][0]["hazardScore"], cur["cells"][1]["hazardScore"] + 0.4)
        self.assertGreater(cur["cells"][0]["rain24hMm"], cur["cells"][1]["rain24hMm"])
        # +48h NW sample 24h window is 120mm (not 240mm)
        nw_48 = next(s for s in fc48["factors"]["spatialSampling"]["samples"] if s["sampleId"] == "nw")
        self.assertEqual(nw_48["rain24hMm"], 120.0)

    def test_india_sample_points_and_db_migration_and_scheduler_lock(self):
        # India sample points should be <= 9 distributed regional points
        pts = select_weather_sample_points({
            "areaKm2": 3287263,
            "centroid": [22.35, 78.67],
            "demGrid": [{"row": r, "col": c, "lat": 8 + r * 3, "lng": 70 + c * 3, "inside": True} for r in range(9) for c in range(9)],
        })
        self.assertGreaterEqual(len(pts), 5)
        self.assertLessEqual(len(pts), 9)

        # Backward-compatible DB migration from v2.0 (without sample_id)
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "legacy.db"
            conn = sqlite3.connect(str(db_file))
            conn.executescript(
                """
                CREATE TABLE study_areas (id TEXT PRIMARY KEY, name TEXT, source TEXT, preset_id TEXT, geojson_json TEXT, bbox_json TEXT, centroid_json TEXT, area_km2 INTEGER, dem_live INTEGER, weather_live INTEGER, dem_grid_json TEXT, dem_stats_json TEXT, live_weather_json TEXT, created_at TEXT, updated_at TEXT);
                INSERT INTO study_areas VALUES ('kodagu','Kodagu','Preset','kodagu','{}','{}','[12.3,75.7]',4100,0,0,'[]','{}','{}','2026-01-01','2026-01-01');
                CREATE TABLE weather_observations (id INTEGER PRIMARY KEY AUTOINCREMENT, study_area_id TEXT NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL, obs_time_utc TEXT NOT NULL, retrieved_at_utc TEXT NOT NULL, rainfall_mm REAL, rainfall_intensity_mmh REAL, soil_moisture_pct REAL, temp_c REAL, source TEXT NOT NULL, product TEXT NOT NULL, units TEXT NOT NULL DEFAULT 'mm,%,C', quality_status TEXT NOT NULL DEFAULT 'valid', UNIQUE(study_area_id, source, obs_time_utc));
                INSERT INTO weather_observations (study_area_id, lat, lng, obs_time_utc, retrieved_at_utc, rainfall_mm, source, product) VALUES ('kodagu', 12.3, 75.7, '2026-07-01T00:00:00+00:00', '2026-07-01T00:05:00+00:00', 12.5, 'open_meteo', 'hourly');
                CREATE TABLE weather_forecasts (id INTEGER PRIMARY KEY AUTOINCREMENT, study_area_id TEXT NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL, init_time_utc TEXT NOT NULL, valid_time_utc TEXT NOT NULL, horizon_hours INTEGER NOT NULL, forecast_model TEXT NOT NULL, precip_mm REAL, soil_moisture_pct REAL, temp_c REAL, source TEXT NOT NULL, retrieved_at_utc TEXT NOT NULL, quality_status TEXT NOT NULL DEFAULT 'valid', UNIQUE(study_area_id, source, init_time_utc, valid_time_utc));
                CREATE TABLE rainfall_accumulations (id INTEGER PRIMARY KEY AUTOINCREMENT, study_area_id TEXT NOT NULL, computed_at_utc TEXT NOT NULL, ref_time_utc TEXT NOT NULL, source TEXT NOT NULL, acc_1h_mm REAL, acc_3h_mm REAL, acc_6h_mm REAL, acc_12h_mm REAL, acc_24h_mm REAL, acc_48h_mm REAL, acc_72h_mm REAL, acc_7d_mm REAL, acc_15d_mm REAL, peak_intensity_mmh REAL, completeness_ratio REAL NOT NULL, is_complete INTEGER NOT NULL DEFAULT 1);
                """
            )
            conn.commit()
            conn.close()

            migrated_db = GeoRiskDatabase(db_path=db_file)
            rows = migrated_db.list_weather_observations("kodagu")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["sample_id"], "centroid")
            self.assertEqual(rows[0]["rainfall_mm"], 12.5)

            # Scheduler lock guard prevents duplicate schedulers on same lockfile
            pipe = DynamicPipelineRunner(migrated_db, allow_external_network=False)
            lock_p = Path(tmp) / "sched.lock"
            s1 = BackgroundRefreshManager(migrated_db, pipe, interval_sec=600, lock_path=lock_p)
            s2 = BackgroundRefreshManager(migrated_db, pipe, interval_sec=600, lock_path=lock_p)
            self.assertTrue(s1.start())
            self.assertFalse(s2.start())
            s1.stop()
            s2.stop()


class DynamicSystemAPITests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "api_dyn.db"
        self.db = GeoRiskDatabase(db_path=self.db_path)
        self.registry = ProviderRegistry(providers=[MockWeatherProvider(rain_mmh=3.5, fc_mmh=5.0)])
        self.app = create_app(
            db=self.db,
            allow_external_network=True,
            registry=self.registry,
            enable_scheduler=False,
        )
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        self.tmpdir.cleanup()

    def test_dynamic_refresh_and_endpoints(self):
        ref = self.client.post("/api/risk/refresh")
        self.assertEqual(ref.status_code, 200)
        self.assertTrue(ref.json()["refreshed"])

        cur_w = self.client.get("/api/weather/current")
        self.assertEqual(cur_w.status_code, 200)
        self.assertTrue(cur_w.json()["available"])

        fc_w = self.client.get("/api/weather/forecast?limit=10&offset=0")
        self.assertEqual(fc_w.status_code, 200)
        self.assertEqual(len(fc_w.json()["forecasts"]), 10)

        hist_w = self.client.get("/api/weather/history?limit=12&offset=0")
        self.assertEqual(hist_w.status_code, 200)
        self.assertEqual(len(hist_w.json()["observations"]), 12)

        acc = self.client.get("/api/rainfall/accumulations")
        self.assertEqual(acc.status_code, 200)
        self.assertEqual(acc.json()["accumulations"]["acc_24h_mm"], 84.0)

        th = self.client.get("/api/rainfall/thresholds")
        self.assertEqual(th.status_code, 200)
        self.assertFalse(th.json()["evaluation"]["calibrated"])

        rc = self.client.get("/api/risk/current")
        self.assertEqual(rc.status_code, 200)
        self.assertTrue(rc.json()["available"])
        self.assertIn("dataConfidence", rc.json()["snapshot"])

        rf = self.client.get("/api/risk/forecast?horizon=24")
        self.assertEqual(rf.status_code, 200)
        self.assertTrue(rf.json()["available"])

        tl = self.client.get("/api/risk/timeline")
        self.assertEqual(tl.status_code, 200)
        self.assertGreaterEqual(len(tl.json()["timeline"]), 1)

        rg = self.client.get("/api/risk/regions")
        self.assertEqual(rg.status_code, 200)
        self.assertGreaterEqual(len(rg.json()["regions"]), 1)

        ds = self.client.get("/api/data-sources/status")
        self.assertEqual(ds.status_code, 200)
        self.assertEqual(ds.json()["sources"][0]["status"], "ok")

        bt = self.client.get("/api/backtest")
        self.assertEqual(bt.status_code, 200)
        self.assertIn("sufficient", bt.json())

    def test_admin_endpoints_protected_and_validated(self):
        # Without GEORISK_ADMIN_TOKEN -> 503 disabled
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEORISK_ADMIN_TOKEN", None)
            r = self.client.get("/api/admin/risk-model/config")
            self.assertEqual(r.status_code, 503)

        # With GEORISK_ADMIN_TOKEN set -> 401 on missing/wrong token, 200 on valid token
        with patch.dict(os.environ, {"GEORISK_ADMIN_TOKEN": "secret-admin-token"}):
            self.assertEqual(self.client.get("/api/admin/risk-model/config").status_code, 401)
            self.assertEqual(
                self.client.get("/api/admin/risk-model/config", headers={"X-Admin-Token": "wrong"}).status_code,
                401,
            )
            ok_get = self.client.get(
                "/api/admin/risk-model/config",
                headers={"X-Admin-Token": "secret-admin-token"},
            )
            self.assertEqual(ok_get.status_code, 200)

            # Invalid threshold ordering -> 422
            bad_post = self.client.post(
                "/api/admin/risk-model/config",
                headers={"X-Admin-Token": "secret-admin-token"},
                json={
                    "model_version": "1.0.1",
                    "risk_thresholds": {"low": 0.8, "moderate": 0.4, "high": 0.6, "very_high": 0.9},
                },
            )
            self.assertEqual(bad_post.status_code, 422)

            # Valid config update
            good_post = self.client.post(
                "/api/admin/risk-model/config",
                headers={"X-Admin-Token": "secret-admin-token"},
                json={"model_version": "1.0.1", "rainfall_weight": 0.7, "soil_moisture_weight": 0.3},
            )
            self.assertEqual(good_post.status_code, 200)
            self.assertEqual(good_post.json()["config"]["model_version"], "1.0.1")


if __name__ == "__main__":
    unittest.main()
