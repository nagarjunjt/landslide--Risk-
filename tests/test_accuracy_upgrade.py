"""Comprehensive tests for Raster GIS, WGS84 geodesic area reconciliation, validation, uncertainty, and Gemini GIS tools."""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.ai_service import GeminiAssistantService
from backend.data_registry import build_data_source_registry, compute_uncertainty_and_sensitivity
from backend.db import GeoRiskDatabase
from backend.gis_engine import build_grid_cells, populate_dem_slopes, synthetic_elevations
from backend.raster_gis import (
    analyze_polygon_risk,
    compute_risk_zone_areas,
    generate_risk_zone_polygons_geojson,
    wgs84_geometry_area_m2,
)
from backend.server import create_app
from backend.validation_engine import run_landslide_validation


class AccuracyUpgradeTests(unittest.TestCase):
    def _make_sample_area(self, with_hole=False):
        # 12.2..12.6 N, 75.5..75.9 E
        outer = [[75.5, 12.2], [75.9, 12.2], [75.9, 12.6], [75.5, 12.6], [75.5, 12.2]]
        coords = [outer]
        if with_hole:
            hole = [[75.65, 12.35], [75.75, 12.35], [75.75, 12.45], [75.65, 12.45], [75.65, 12.35]]
            coords.append(hole)
        geojson = {"type": "Polygon", "coordinates": coords}
        bbox = {"minLat": 12.2, "maxLat": 12.6, "minLng": 75.5, "maxLng": 75.9}
        centroid = [12.4, 75.7]
        cells, _, _, d_lat, d_lng = build_grid_cells(geojson, bbox, grid_size=7)
        elevs = synthetic_elevations(cells, base_elev=900, relief_scale=600)
        cells, dem_stats = populate_dem_slopes(cells, elevs, centroid, d_lat, d_lng, grid_size=7)
        for i, c in enumerate(cells):
            score = round(0.15 + (i % 7) * 0.12, 4)
            c["susceptibilityScore"] = min(0.95, score)
            c["susceptibilityClass"] = (
                "Very High" if score >= 0.72 else
                "High" if score >= 0.54 else
                "Moderate" if score >= 0.36 else
                "Low" if score >= 0.20 else "Very Low"
            )
            c["riskClass"] = c["susceptibilityClass"]
        return {
            "id": "test-area",
            "name": "Test Geodesic Area",
            "geojson": geojson,
            "bbox": bbox,
            "centroid": centroid,
            "areaKm2": 1800,
            "demLive": True,
            "weatherLive": True,
            "demGrid": cells,
            "demStats": dem_stats,
        }

    def test_raster_terrain_derivatives_and_crs_metadata(self):
        area = self._make_sample_area()
        meta = area["demStats"]["rasterMeta"]
        self.assertEqual(meta["crs"], "EPSG:4326")
        self.assertEqual(meta["gridShape"], [7, 7])
        for c in area["demGrid"]:
            for key in ("slope", "aspectDeg", "planCurvature", "profileCurvature", "tri", "relativeReliefM", "twi", "convergence"):
                self.assertIn(key, c)

    def test_wgs84_area_reconciliation_and_hole_preservation(self):
        area_solid = self._make_sample_area(with_hole=False)
        area_hole = self._make_sample_area(with_hole=True)

        res_solid = compute_risk_zone_areas(area_solid, None, mode="static")
        res_hole = compute_risk_zone_areas(area_hole, None, mode="static")

        self.assertTrue(res_solid["reconciled"])
        self.assertTrue(res_hole["reconciled"])
        self.assertLessEqual(res_solid["reconciliationDiffPct"], 0.1)
        self.assertLessEqual(res_hole["reconciliationDiffPct"], 0.1)
        # Hole area (~0.1 deg x 0.1 deg ~ 120 km2) must reduce total study-area size
        self.assertGreater(res_solid["totalAreaKm2"], res_hole["totalAreaKm2"] + 80.0)

        # Zone polygons preserve GeoJSON structure & area
        fc = generate_risk_zone_polygons_geojson(area_hole, None, mode="static")
        self.assertEqual(fc["type"], "FeatureCollection")
        self.assertGreater(len(fc["features"]), 0)
        self.assertEqual(fc["properties"]["crs"], "EPSG:4326")

    def test_validation_insufficient_inventory_and_spatial_split(self):
        area = self._make_sample_area()
        # Synthetic DEM hotspots must NOT pass as verified inventory
        synthetic_inv = [{"name": "Test DEM Hotspot #1", "lat": 12.3, "lng": 75.6, "notes": "Auto-generated DEM hotspot"}]
        val_empty = run_landslide_validation(area["demGrid"], synthetic_inv)
        self.assertFalse(val_empty["available"])
        self.assertIsNone(val_empty["rocAuc"])
        self.assertIn("insufficient verified landslide inventory", val_empty["statusMessage"].lower())

        # Verified historical inventory >= 20 events across latitudes
        verified_inv = [
            {"name": f"Historical Slide {i}", "lat": 12.21 + (i % 10) * 0.038, "lng": 75.52 + (i // 10) * 0.18 + (i % 3) * 0.04, "notes": "Field verified"}
            for i in range(22)
        ]
        val_ok = run_landslide_validation(area["demGrid"], verified_inv)
        self.assertTrue(val_ok["available"])
        self.assertIsNotNone(val_ok["rocAuc"])
        self.assertIn("nonEventSampleCount", val_ok)
        self.assertIn("trainEventCount", val_ok)
        self.assertIn("holdoutEventCount", val_ok)
        self.assertIn("tp", val_ok["confusionMatrix"])
        self.assertIsNotNone(val_ok["spatialHoldoutMetrics"])
        self.assertGreater(len(val_ok["predictionRateCurve"]), 0)

    def test_data_registry_uncertainty_and_polygon_query(self):
        area = self._make_sample_area()
        reg = build_data_source_registry(area)
        cats = {r["id"]: r["dataCategory"] for r in reg}
        self.assertEqual(cats["dem_elevation"], "Remotely Sensed")
        self.assertEqual(cats["lulc_proxy"], "Proxy")
        self.assertEqual(cats["geology_proxy"], "Proxy")

        val = run_landslide_validation(area["demGrid"], [])
        unc = compute_uncertainty_and_sensitivity(area, {"modelVersion": "ahp-wo-1.0.0", "weights": {"slope": 0.4, "elevation": 0.2, "drainage": 0.2, "lulc_proxy": 0.1, "geology_proxy": 0.1}}, val)
        self.assertEqual(unc["dataCompletenessPct"], 100.0)
        self.assertIn("lulc_proxy", unc["proxyCriteria"])
        self.assertIn("cellsChangingClassOnWeightShiftPct", unc["sensitivityAnalysis"])

        poly_res = analyze_polygon_risk(
            {"type": "Polygon", "coordinates": [[[75.6, 12.3], [75.8, 12.3], [75.8, 12.5], [75.6, 12.5], [75.6, 12.3]]]},
            area,
        )
        self.assertGreater(poly_res["polygonAreaKm2"], 0)
        self.assertGreater(poly_res["intersectingCellCount"], 0)

    def test_accuracy_api_endpoints_and_gemini_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            db = GeoRiskDatabase(db_path=db_path)
            app = create_app(db=db, allow_external_network=False)
            client = TestClient(app)

            r = client.get("/api/study-areas/kodagu/accuracy-report")
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertIn("staticSusceptibilityAreas", body)
            self.assertTrue(body["staticSusceptibilityAreas"]["reconciled"])
            self.assertIn("dataRegistry", body)
            self.assertIn("validation", body)
            self.assertIn("uncertainty", body)

            r_geo = client.get("/api/study-areas/kodagu/risk-zones.geojson?mode=static")
            self.assertEqual(r_geo.status_code, 200)
            self.assertEqual(r_geo.json()["type"], "FeatureCollection")

            # Analyze a second study area so compare_study_areas has two persisted areas
            r_ana = client.post("/api/study-areas/analyze", json={"presetId": "wayanad"})
            self.assertEqual(r_ana.status_code, 200)

            # Verify Gemini backend GIS tools directly
            ai = GeminiAssistantService(db)
            actions = []
            reg_out = ai.execute_tool("get_data_source_registry", {"study_area_id": "kodagu"}, actions)
            self.assertGreater(len(reg_out["registry"]), 0)
            area_out = ai.execute_tool("get_risk_zone_areas", {"study_area_id": "kodagu", "mode": "static"}, actions)
            self.assertTrue(area_out["reconciled"])
            cmp_out = ai.execute_tool("compare_study_areas", {"study_area_a": "kodagu", "study_area_b": "wayanad"}, actions)
            self.assertIn("areaA", cmp_out)
            self.assertIn("areaB", cmp_out)
            exp_out = ai.execute_tool("explain_cell_score", {"cell_id": 24, "study_area_id": "kodagu"}, actions)
            self.assertIn("weightedContributions", exp_out)

    def test_legacy_study_area_migration_preserves_history(self):
        from backend.migration import find_legacy_study_areas, migrate_all_legacy_study_areas
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy_test.db"
            db = GeoRiskDatabase(db_path=db_path)
            create_app(db=db, allow_external_network=False)
            # Force Kodagu back to a 49-cell legacy grid without rasterMeta
            kodagu = db.get_study_area("kodagu")
            legacy_grid = kodagu["demGrid"][:49]
            legacy_stats = {k: v for k, v in (kodagu.get("demStats") or {}).items() if k != "rasterMeta"}
            db.update_study_area_migration("kodagu", dem_live=True, dem_grid=legacy_grid, dem_stats=legacy_stats)
            snaps_before = len(db.list_snapshots(50))

            pending = find_legacy_study_areas(db)
            self.assertEqual([p["id"] for p in pending], ["kodagu"])

            report = migrate_all_legacy_study_areas(db, allow_external_network=False)
            self.assertEqual(report["migratedCount"], 1)
            self.assertEqual(report["results"][0]["previousCells"], 49)
            self.assertEqual(report["results"][0]["newCells"], 225)

            migrated = db.get_study_area("kodagu")
            self.assertEqual(len(migrated["demGrid"]), 225)
            self.assertIn("rasterMeta", migrated["demStats"])
            self.assertEqual(len(db.list_snapshots(50)), snaps_before)
            self.assertEqual(find_legacy_study_areas(db), [])

    def test_slope_aspect_and_5m_sea_exclusion(self):
        from backend.dynamic_risk_engine import compute_static_susceptibility_score
        from backend.weighted_overlay import run_weighted_overlay

        geojson = {"type": "Polygon", "coordinates": [[[75.5, 12.2], [75.9, 12.2], [75.9, 12.6], [75.5, 12.6], [75.5, 12.2]]]}
        bbox = {"minLat": 12.2, "maxLat": 12.6, "minLng": 75.5, "maxLng": 75.9}
        cells, _, _, d_lat, d_lng = build_grid_cells(geojson, bbox, grid_size=5)
        # First two rows <= 5m (0m sea & 4m coastal), remaining rows > 5m hill
        elevs = [0 if i < 5 else (4 if i < 10 else 250 + i * 25) for i in range(25)]
        cells, dem_stats = populate_dem_slopes(cells, elevs, [12.4, 75.7], d_lat, d_lng, grid_size=5)

        # Flat/sea cells (row 0) have < 1.0 deg slope (no artificial 1.5 deg floor) and riskExcluded=True
        self.assertLess(cells[0]["slope"], 1.0)
        self.assertTrue(cells[0]["isSeaOrOcean"])
        self.assertTrue(cells[0]["riskExcluded"])
        self.assertTrue(cells[6]["riskExcluded"])  # 4m coastal <= 5m
        self.assertFalse(cells[20]["riskExcluded"])  # > 5m

        weights = {"slope": 0.4, "elevation": 0.2, "drainage": 0.2, "lulc_proxy": 0.1, "geology_proxy": 0.1}
        wo = run_weighted_overlay(cells, dem_stats, weights)
        self.assertEqual(wo["excludedCells"], 10)
        self.assertEqual(wo["completeCells"], 15)
        self.assertIsNone(cells[0]["susceptibilityScore"])
        self.assertEqual(cells[0]["riskClass"], "No Risk")
        self.assertIsNone(compute_static_susceptibility_score(cells[0]))
        self.assertIsNotNone(cells[20]["susceptibilityScore"])
        self.assertIsNotNone(compute_static_susceptibility_score(cells[20]))

        area_obj = {"id": "coast-hill", "name": "Coastal Hill", "geojson": geojson, "bbox": bbox, "demGrid": cells}
        areas = compute_risk_zone_areas(area_obj, None, mode="static")
        self.assertTrue(areas["reconciled"])
        self.assertGreater(areas["unclassifiedAreaKm2"], 0.0)

    def test_exposure_geojson_upload_intersection_and_gemini_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "exp_test.db"
            db = GeoRiskDatabase(db_path=db_path)
            app = create_app(db=db, allow_external_network=False)
            client = TestClient(app)

            # Without Overpass or uploaded GeoJSON, exposure must be unavailable (no fabrication)
            r0 = client.get("/api/study-areas/kodagu/exposure?mode=static")
            self.assertEqual(r0.status_code, 200)
            self.assertFalse(r0.json()["available"])

            # Upload real infrastructure GeoJSON inside Kodagu bbox (~12.2..12.6, 75.5..75.9)
            fc = {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"name": "NH-275", "highway": "primary"},
                        "geometry": {"type": "LineString", "coordinates": [[75.60, 12.35], [75.80, 12.45]]},
                    },
                    {
                        "type": "Feature",
                        "properties": {"name": "Madikeri Town", "place": "town"},
                        "geometry": {"type": "Point", "coordinates": [75.74, 12.42]},
                    },
                    {
                        "type": "Feature",
                        "properties": {"name": "District Hospital", "amenity": "hospital"},
                        "geometry": {"type": "Point", "coordinates": [75.73, 12.41]},
                    },
                ],
            }
            r_up = client.post("/api/study-areas/kodagu/exposure/upload", json=fc)
            self.assertEqual(r_up.status_code, 200)
            up = r_up.json()
            self.assertTrue(up["available"])
            self.assertEqual(up["totalRoadCount"], 1)
            self.assertGreater(up["totalRoadKm"], 15.0)
            self.assertIn("exposedRoads", up)
            self.assertEqual(up["totalSettlements"], 1)
            self.assertEqual(up["totalFacilities"], 1)

            ai = GeminiAssistantService(db)
            actions = []
            exp_tool = ai.execute_tool("get_exposure_summary", {"study_area_id": "kodagu", "mode": "static"}, actions)
            self.assertTrue(exp_tool["available"])
            self.assertGreater(exp_tool["totalRoadKm"], 15.0)

            r_sim = client.get("/api/study-areas/kodagu/runout-simulation")
            self.assertEqual(r_sim.status_code, 200)
            sim = r_sim.json()
            self.assertTrue(sim["available"])
            self.assertIn("uncalibrated", sim["disclaimer"].lower())
            self.assertGreater(sim["initiationCount"], 0)
            self.assertGreater(len(sim["runoutPaths"]), 0)


if __name__ == "__main__":
    unittest.main()
