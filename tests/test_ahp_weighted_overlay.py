"""Deterministic unit & integration tests for AHP + Weighted Overlay backend pipeline."""

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.ahp_engine import (
    AHPConsistencyError,
    DEFAULT_CRITERIA_KEYS,
    DEFAULT_PAIRWISE_MATRIX,
    compute_ahp,
)
from backend.data_providers import ProviderRegistry
from backend.data_providers.base import BaseWeatherProvider, ProviderResult, WeatherForecast, WeatherObservation
from backend.db import GeoRiskDatabase
from backend.server import create_app
from backend.weighted_overlay import (
    run_weighted_overlay,
    standardize_drainage_convergence,
    standardize_elevation,
    standardize_slope,
)


class _MockWeather(BaseWeatherProvider):
    name = "open_meteo"

    def fetch(self, lat: float, lng: float, past_days: int = 15, forecast_days: int = 3) -> ProviderResult:
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        ret = now.isoformat(timespec="seconds")
        obs = [
            WeatherObservation(
                lat=lat,
                lng=lng,
                obs_time_utc=(now - timedelta(hours=h)).isoformat(timespec="seconds"),
                retrieved_at_utc=ret,
                rainfall_mm=3.0,
                rainfall_intensity_mmh=3.0,
                soil_moisture_pct=40.0,
                temp_c=21.0,
                source=self.name,
                product="mock",
            )
            for h in range(48, 0, -1)
        ]
        fcs = [
            WeatherForecast(
                lat=lat,
                lng=lng,
                init_time_utc=ret,
                valid_time_utc=(now + timedelta(hours=h)).isoformat(timespec="seconds"),
                horizon_hours=h,
                forecast_model="mock",
                precip_mm=4.0,
                soil_moisture_pct=42.0,
                temp_c=21.0,
                source=self.name,
                retrieved_at_utc=ret,
            )
            for h in range(1, 25)
        ]
        return ProviderResult(provider_name=self.name, ok=True, status="ok", observations=obs, forecasts=fcs)


class AHPEngineTests(unittest.TestCase):
    def test_default_matrix_consistency_and_weights(self):
        res = compute_ahp(DEFAULT_CRITERIA_KEYS, DEFAULT_PAIRWISE_MATRIX)
        self.assertTrue(res["isConsistent"])
        self.assertLessEqual(res["cr"], 0.10)
        self.assertAlmostEqual(sum(res["weights"].values()), 1.0, places=5)
        # Slope is highest-weighted criterion in default matrix
        self.assertGreater(res["weights"]["slope"], res["weights"]["elevation"])

    def test_1x1_and_2x2_special_cases(self):
        r1 = compute_ahp(["slope"], [[1.0]])
        self.assertEqual(r1["weights"], {"slope": 1.0})
        self.assertEqual(r1["cr"], 0.0)
        self.assertTrue(r1["isConsistent"])

        r2 = compute_ahp(["slope", "elevation"], [[1.0, 3.0], [1.0 / 3.0, 1.0]])
        self.assertAlmostEqual(r2["weights"]["slope"], 0.75, places=4)
        self.assertAlmostEqual(r2["weights"]["elevation"], 0.25, places=4)
        self.assertTrue(r2["isConsistent"])

    def test_invalid_matrices_rejected(self):
        # Non-positive entry
        with self.assertRaises(ValueError):
            compute_ahp(["a", "b"], [[1.0, -2.0], [-0.5, 1.0]])
        # Diagonal != 1
        with self.assertRaises(ValueError):
            compute_ahp(["a", "b"], [[2.0, 1.0], [1.0, 1.0]])
        # Broken reciprocal
        with self.assertRaises(ValueError):
            compute_ahp(["a", "b"], [[1.0, 3.0], [3.0, 1.0]])
        # Dimension mismatch
        with self.assertRaises(ValueError):
            compute_ahp(["a", "b", "c"], [[1.0, 2.0], [0.5, 1.0]])

    def test_inconsistent_matrix_rejected_unless_override(self):
        # Strongly inconsistent 3x3: A>B(9), B>C(9), C>A(9)
        inconsistent = [
            [1.0, 9.0, 1.0 / 9.0],
            [1.0 / 9.0, 1.0, 9.0],
            [9.0, 1.0 / 9.0, 1.0],
        ]
        with self.assertRaises(AHPConsistencyError) as ctx:
            compute_ahp(["a", "b", "c"], inconsistent, cr_threshold=0.10)
        self.assertGreater(ctx.exception.cr, 0.10)

        # Explicit research override succeeds and records overrideUsed=True
        overridden = compute_ahp(["a", "b", "c"], inconsistent, cr_threshold=0.10, allow_inconsistent_override=True)
        self.assertFalse(overridden["isConsistent"])
        self.assertTrue(overridden["overrideUsed"])


class WeightedOverlayTests(unittest.TestCase):
    def test_standardization_and_missing_criteria_handling(self):
        self.assertIsNone(standardize_slope(None))
        self.assertIsNone(standardize_elevation(None, 0, 1000))
        self.assertIsNone(standardize_drainage_convergence(None))
        self.assertGreater(standardize_slope(38.0), standardize_slope(5.0))
        self.assertGreater(standardize_drainage_convergence(60.0), standardize_drainage_convergence(-60.0))

        # Weight sum validation
        with self.assertRaises(ValueError):
            run_weighted_overlay([], {"minElev": 0, "maxElev": 1000}, {"slope": 0.5, "elevation": 0.1})

        cells = [
            {"id": 0, "lat": 12.4, "lng": 75.7, "elev": 900, "slope": 35.0, "convergence": 25.0, "inside": True},
            {"id": 1, "lat": 12.3, "lng": 75.6, "elev": 500, "slope": None, "convergence": 0.0, "inside": True},
        ]
        weights = compute_ahp(DEFAULT_CRITERIA_KEYS, DEFAULT_PAIRWISE_MATRIX)["weights"]
        summary = run_weighted_overlay(cells, {"minElev": 400, "maxElev": 1200}, weights)

        self.assertEqual(summary["completeCells"], 1)
        self.assertEqual(summary["incompleteCells"], 1)
        self.assertIsNotNone(cells[0]["susceptibilityScore"])
        self.assertFalse(cells[0]["incomplete"])
        # Missing slope must mark cell incomplete and NOT silently replace with 0
        self.assertTrue(cells[1]["incomplete"])
        self.assertIsNone(cells[1]["susceptibilityScore"])
        self.assertEqual(cells[1]["riskClass"], "Incomplete")

    def test_reproducibility(self):
        weights = compute_ahp(DEFAULT_CRITERIA_KEYS, DEFAULT_PAIRWISE_MATRIX)["weights"]
        c1 = [{"id": 0, "lat": 12.4, "lng": 75.7, "elev": 850, "slope": 28.0, "convergence": 15.0, "inside": True}]
        c2 = [{"id": 0, "lat": 12.4, "lng": 75.7, "elev": 850, "slope": 28.0, "convergence": 15.0, "inside": True}]
        run_weighted_overlay(c1, {"minElev": 400, "maxElev": 1200}, weights)
        run_weighted_overlay(c2, {"minElev": 400, "maxElev": 1200}, weights)
        self.assertEqual(c1[0]["susceptibilityScore"], c2[0]["susceptibilityScore"])


class AHPIntegrationAndVersioningTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db = GeoRiskDatabase(db_path=Path(self.tmpdir.name) / "ahp_int.db")
        self.registry = ProviderRegistry(providers=[_MockWeather()])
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

    def test_ahp_endpoints_versioning_and_dynamic_integration(self):
        cfg_res = self.client.get("/api/ahp/config")
        self.assertEqual(cfg_res.status_code, 200)
        self.assertEqual(cfg_res.json()["ahpConfig"]["modelVersion"], "ahp-wo-1.0.0")
        self.assertFalse(cfg_res.json()["ahpConfig"]["calibrated"])

        wo_res = self.client.get("/api/ahp/weighted-overlay")
        self.assertEqual(wo_res.status_code, 200)
        self.assertGreater(len(wo_res.json()["cells"]), 0)
        self.assertIn("susceptibilityScore", wo_res.json()["cells"][0])

        # Refresh dynamic risk -> uses Weighted Overlay susceptibility
        self.client.post("/api/risk/refresh")
        scen_before = self.client.post("/api/risk/scenario", json={"rainfallDeltaMm": 40.0}).json()

        # Admin endpoint protection
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEORISK_ADMIN_TOKEN", None)
            self.assertEqual(
                self.client.post("/api/admin/ahp/config", json={"criteria": DEFAULT_CRITERIA_KEYS, "matrix": DEFAULT_PAIRWISE_MATRIX}).status_code,
                503,
            )

        with patch.dict(os.environ, {"GEORISK_ADMIN_TOKEN": "ahp-secret"}):
            self.assertEqual(
                self.client.post("/api/admin/ahp/config", json={"criteria": DEFAULT_CRITERIA_KEYS, "matrix": DEFAULT_PAIRWISE_MATRIX}).status_code,
                401,
            )

            # Inconsistent 3x3 matrix rejected with 422
            bad = self.client.post(
                "/api/admin/ahp/config",
                headers={"X-Admin-Token": "ahp-secret"},
                json={"criteria": ["a", "b", "c"], "matrix": [[1, 9, 1 / 9], [1 / 9, 1, 9], [9, 1 / 9, 1]]},
            )
            self.assertEqual(bad.status_code, 422)

            # Valid new matrix creates new version ahp-wo-2.0.0 and updates dynamic & scenario results
            new_mat = [
                [1.0, 5.0, 5.0, 4.0, 4.0],
                [0.2, 1.0, 1.0, 1.0, 1.0],
                [0.2, 1.0, 1.0, 1.0, 1.0],
                [0.25, 1.0, 1.0, 1.0, 1.0],
                [0.25, 1.0, 1.0, 1.0, 1.0],
            ]
            ok = self.client.post(
                "/api/admin/ahp/config",
                headers={"X-Admin-Token": "ahp-secret"},
                json={"criteria": DEFAULT_CRITERIA_KEYS, "matrix": new_mat, "modelVersion": "ahp-wo-2.0.0"},
            )
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(ok.json()["ahpConfig"]["modelVersion"], "ahp-wo-2.0.0")

            scen_after = self.client.post("/api/risk/scenario", json={"rainfallDeltaMm": 40.0}).json()
            self.assertNotEqual(scen_before["baseline"]["hazardScore"], scen_after["baseline"]["hazardScore"])


if __name__ == "__main__":
    unittest.main()
