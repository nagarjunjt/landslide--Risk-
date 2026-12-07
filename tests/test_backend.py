"""Unit and FastAPI integration tests for GeoRisk full-stack backend."""

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import DEFAULT_GRID_SIZE, DEFAULT_WEIGHTS
from backend.db import GeoRiskDatabase
from backend.gis_engine import (
    compute_ahp_consistency_ratio,
    compute_polygon_area_km2,
    is_point_in_geojson,
)
from backend.presets import create_circle_geojson
from backend.server import create_app


class GeoRiskFastAPITestCase(unittest.TestCase):
    """Tests GIS calculations, SQLite persistence, and all FastAPI routes."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_georisk.db"
        self.db = GeoRiskDatabase(db_path=self.db_path)
        self.app = create_app(db=self.db, allow_external_network=False)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        self.tmpdir.cleanup()

    def test_ahp_consistency_and_polygon_with_hole(self):
        cr = compute_ahp_consistency_ratio(DEFAULT_WEIGHTS)
        self.assertLess(cr, 0.10)

        circle = create_circle_geojson(12.355, 75.735, 10, sides=32)
        area = compute_polygon_area_km2(circle)
        self.assertGreater(area, 280)
        self.assertLess(area, 340)

        # Polygon with an interior hole: point inside hole should be outside polygon
        poly_with_hole = {
            "type": "Polygon",
            "coordinates": [
                [[75.0, 12.0], [76.0, 12.0], [76.0, 13.0], [75.0, 13.0], [75.0, 12.0]],
                [[75.4, 12.4], [75.6, 12.4], [75.6, 12.6], [75.4, 12.6], [75.4, 12.4]],
            ],
        }
        self.assertTrue(is_point_in_geojson(12.1, 75.1, poly_with_hole))
        self.assertFalse(is_point_in_geojson(12.5, 75.5, poly_with_hole))
        hole_area = compute_polygon_area_km2(poly_with_hole)
        self.assertLess(hole_area, 12000)

    def test_health_and_bootstrap(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "ok")

        boot = self.client.get("/api/bootstrap")
        self.assertEqual(boot.status_code, 200)
        data = boot.json()
        self.assertEqual(data["studyArea"]["id"], "kodagu")
        self.assertEqual(len(data["studyArea"]["demGrid"]), DEFAULT_GRID_SIZE * DEFAULT_GRID_SIZE)
        self.assertEqual(len(data["inventory"]), 12)
        self.assertEqual(len(data["presets"]), 9)
        self.assertIn("indiaBoundary", data)
        self.assertIn("rocCurve", data["computed"])

    def test_india_national_preset_and_adaptive_grid(self):
        india = self.client.post("/api/study-areas/analyze", json={"presetId": "india"})
        self.assertEqual(india.status_code, 200)
        sa = india.json()["studyArea"]
        self.assertEqual(sa["id"], "india")
        self.assertEqual(sa["geojson"]["type"], "MultiPolygon")
        self.assertEqual(len(sa["demGrid"]), 81)
        self.assertGreater(sa["areaKm2"], 2500000)
        self.assertEqual(len(india.json()["inventory"]), 16)

    def test_analyze_readonly_get_activate_and_delete(self):
        wayanad = self.client.post("/api/study-areas/analyze", json={"presetId": "wayanad"})
        self.assertEqual(wayanad.status_code, 200)
        self.assertEqual(wayanad.json()["studyArea"]["id"], "wayanad")
        self.assertEqual(len(wayanad.json()["inventory"]), 5)

        # GET /api/study-areas/kodagu must be read-only (wayanad stays active)
        ro = self.client.get("/api/study-areas/kodagu")
        self.assertEqual(ro.status_code, 200)
        self.assertEqual(ro.json()["studyArea"]["id"], "kodagu")
        self.assertEqual(self.db.get_config()["activeStudyAreaId"], "wayanad")

        # Analyze custom buffer
        custom = self.client.post(
            "/api/study-areas/analyze",
            json={"name": "Shiradi Ghat", "source": "Coords & Radius", "lat": 12.825, "lng": 75.605, "radiusKm": 12},
        )
        self.assertEqual(custom.status_code, 200)
        custom_id = custom.json()["studyArea"]["id"]
        self.assertEqual(len(custom.json()["inventory"]), 6)

        # Reactivate Kodagu and delete custom area
        reactivated = self.client.post("/api/study-areas/kodagu/activate")
        self.assertEqual(reactivated.status_code, 200)
        self.assertEqual(reactivated.json()["studyArea"]["id"], "kodagu")

        deleted = self.client.delete(f"/api/study-areas/{custom_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["deleted"])

    def test_inventory_crud_and_persistence(self):
        created = self.client.post(
            "/api/inventory",
            json={
                "name": "Test Ghat Tension Crack",
                "region": "Field Survey",
                "lat": 12.45,
                "lng": 75.68,
                "slope": 37,
                "rain": 110,
                "severity": "Very High",
            },
        )
        self.assertEqual(created.status_code, 201)
        new_id = created.json()["item"]["id"]
        self.assertEqual(len(created.json()["inventory"]), 13)

        updated = self.client.put(f"/api/inventory/{new_id}", json={"severity": "High", "slope": 33})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["item"]["severity"], "High")
        self.assertEqual(updated.json()["item"]["slope"], 33)

        deleted = self.client.delete(f"/api/inventory/{new_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(len(deleted.json()["inventory"]), 12)

    def test_ahp_config_weather_mode_inspect_and_exports(self):
        ahp_res = self.client.put(
            "/api/config/ahp",
            json={
                "weights": {"slope": 0.40, "rainfall": 0.25, "lulc": 0.10, "geology": 0.10, "soil": 0.10, "drainage": 0.05},
                "thresholds": {"rainMm": 55, "riskScore": 0.65},
            },
        )
        self.assertEqual(ahp_res.status_code, 200)
        self.assertEqual(ahp_res.json()["config"]["weights"]["slope"], 0.40)

        wx_res = self.client.put("/api/config/weather-mode", json={"weatherMode": "live"})
        self.assertEqual(wx_res.status_code, 200)
        self.assertEqual(wx_res.json()["config"]["weatherMode"], "live")

        pt = self.client.get("/api/point-inspect?lat=12.45&lng=75.70")
        self.assertEqual(pt.status_code, 200)
        self.assertIn("lsi", pt.json())
        self.assertIn("slope", pt.json())

        geojson_res = self.client.get("/api/export/kodagu/geojson")
        self.assertEqual(geojson_res.status_code, 200)
        fc = json.loads(geojson_res.text)
        self.assertEqual(fc["type"], "FeatureCollection")
        self.assertGreater(len(fc["features"]), 1)

        csv_res = self.client.get("/api/export/kodagu/csv")
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("Slope_Deg", csv_res.text)

        rep_res = self.client.get("/api/export/kodagu/json")
        self.assertEqual(rep_res.status_code, 200)
        self.assertEqual(rep_res.json()["studyArea"]["id"], "kodagu")

    def test_ahp_normalization_and_decimal_inventory(self):
        ahp_res = self.client.put(
            "/api/config/ahp",
            json={"weights": {"slope": 0.33, "rainfall": 0.33, "lulc": 0.33, "geology": 0.33, "soil": 0.33, "drainage": 0.33}},
        )
        self.assertEqual(ahp_res.status_code, 200)
        total_w = round(sum(ahp_res.json()["config"]["weights"].values()), 2)
        self.assertEqual(total_w, 1.00)

        created = self.client.post(
            "/api/inventory",
            json={"name": "Decimal Slope Test", "lat": 12.40, "lng": 75.70, "slope": 34.6, "rain": 95.4},
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["item"]["slope"], 35)
        self.assertEqual(created.json()["item"]["rain"], 95)

    def test_react_dist_served_when_built(self):
        res = self.client.get("/")
        self.assertIn(res.status_code, (200, 503))


if __name__ == "__main__":
    unittest.main()
