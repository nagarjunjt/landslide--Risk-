"""Tests for Gemini AI Assistant, map action validation, and hypothetical scenario isolation."""

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.ai_service import GeminiAssistantService, validate_map_action
from backend.data_providers import ProviderRegistry
from backend.data_providers.base import BaseWeatherProvider, ProviderResult, WeatherForecast, WeatherObservation
from backend.db import GeoRiskDatabase
from backend.server import create_app


class _MockWeatherProvider(BaseWeatherProvider):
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
                rainfall_mm=2.0,
                rainfall_intensity_mmh=2.0,
                soil_moisture_pct=35.0,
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
                precip_mm=3.0,
                soil_moisture_pct=38.0,
                temp_c=21.0,
                source=self.name,
                retrieved_at_utc=ret,
            )
            for h in range(1, 49)
        ]
        return ProviderResult(provider_name=self.name, ok=True, status="ok", observations=obs, forecasts=fcs)


class _FakeGeminiClient:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0
        self.models = self

    def generate_content(self, model, contents, config):
        if self.fail:
            raise RuntimeError("Simulated upstream Gemini error")
        self.calls += 1
        if self.calls == 1:
            fc1 = SimpleNamespace(name="get_highest_risk_cells", args={"horizon_hours": 0, "limit": 3})
            fc2 = SimpleNamespace(
                name="request_map_action",
                args={"action_type": "set_forecast_horizon", "params": {"horizonHours": 24}},
            )
            return SimpleNamespace(
                function_calls=[fc1, fc2],
                candidates=[SimpleNamespace(content=SimpleNamespace(role="model", parts=[]))],
                text="",
            )
        return SimpleNamespace(
            function_calls=[],
            candidates=[],
            text="Highest-risk cells retrieved from backend. Note: H(x,t) is an uncalibrated model score.",
        )


class AIAndScenarioTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db = GeoRiskDatabase(db_path=Path(self.tmpdir.name) / "ai_test.db")
        self.db.ensure_seeded()
        self.registry = ProviderRegistry(providers=[_MockWeatherProvider()])

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_missing_gemini_api_key_returns_503(self):
        app = create_app(db=self.db, allow_external_network=False, enable_scheduler=False)
        client = TestClient(app)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEMINI_API_KEY", None)
            res = client.post("/api/assistant/chat", json={"message": "Explain the risk"})
            self.assertEqual(res.status_code, 503)
        client.close()

    def test_gemini_api_failure_returns_502(self):
        ai = GeminiAssistantService(db=self.db, client_factory=lambda _k: _FakeGeminiClient(fail=True))
        app = create_app(db=self.db, allow_external_network=False, enable_scheduler=False, assistant_service=ai)
        client = TestClient(app)
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
            res = client.post("/api/assistant/chat", json={"message": "Explain the risk"})
            self.assertEqual(res.status_code, 502)
        client.close()

    def test_invalid_tool_args_and_unauthorized_map_actions(self):
        ai = GeminiAssistantService(db=self.db)
        with self.assertRaises(ValueError):
            ai.execute_tool("get_risk_snapshot", {"horizon_hours": 99}, [])
        with self.assertRaises(ValueError):
            ai.execute_tool("get_cell_details", {}, [])
        with self.assertRaises(ValueError):
            ai.execute_tool("get_cell_details", {"cell_id": 9999}, [])

        # Unauthorized / invalid map actions
        with self.assertRaises(ValueError):
            validate_map_action("execute_js", {"code": "alert(1)"})
        with self.assertRaises(ValueError):
            validate_map_action("fly_to_location", {"lat": 199.0, "lng": 75.0})
        with self.assertRaises(ValueError):
            validate_map_action("set_map_layer", {"layer": "arbitrary_layer"})
        with self.assertRaises(ValueError):
            validate_map_action("set_forecast_horizon", {"horizonHours": 72})

    def test_missing_snapshots_and_gemini_tool_roundtrip(self):
        ai = GeminiAssistantService(db=self.db, client_factory=lambda _k: _FakeGeminiClient(fail=False))
        snap = ai.tool_get_risk_snapshot("kodagu", horizon_hours=24)
        self.assertFalse(snap["available"])
        cmp_res = ai.tool_compare_risk_snapshots("kodagu", 0, 24)
        self.assertFalse(cmp_res["available"])

        app = create_app(
            db=self.db,
            allow_external_network=True,
            registry=self.registry,
            enable_scheduler=False,
            assistant_service=ai,
        )
        client = TestClient(app)
        # Missing forecast before refresh
        fc_miss = client.get("/api/risk/forecast?horizon=24")
        self.assertEqual(fc_miss.status_code, 200)
        self.assertFalse(fc_miss.json()["available"])

        # Refresh then test Gemini tool roundtrip
        client.post("/api/risk/refresh")
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
            chat_res = client.post("/api/assistant/chat", json={"message": "Show highest risk cells"})
            self.assertEqual(chat_res.status_code, 200)
            data = chat_res.json()
            self.assertIn("get_highest_risk_cells", data["toolCallsExecuted"])
            self.assertEqual(data["mapActions"][0]["type"], "set_forecast_horizon")
            self.assertEqual(data["mapActions"][0]["params"]["horizonHours"], 24)
        client.close()

    def test_scenario_isolation_does_not_mutate_db(self):
        app = create_app(
            db=self.db,
            allow_external_network=True,
            registry=self.registry,
            enable_scheduler=False,
        )
        client = TestClient(app)

        # Without baseline observations -> 400
        no_base = client.post("/api/risk/scenario", json={"rainfallDeltaMm": 30})
        self.assertEqual(no_base.status_code, 400)

        client.post("/api/risk/refresh")
        obs_before = len(self.db.list_weather_observations("kodagu", limit=500))
        tl_before = len(self.db.list_dynamic_risk_timeline("kodagu", limit=100))

        scen = client.post(
            "/api/risk/scenario",
            json={
                "studyAreaId": "kodagu",
                "horizonHours": 0,
                "windowHours": 72,
                "rainfallDeltaMm": 60.0,
                "soilMoistureDeltaPct": 10.0,
                "intensityProfile": "peak_burst",
            },
        )
        self.assertEqual(scen.status_code, 200)
        sdata = scen.json()
        self.assertTrue(sdata["hypothetical"])
        self.assertEqual(sdata["windowHours"], 72)
        self.assertEqual(sdata["intensityProfile"], "peak_burst")
        self.assertIn("cells", sdata["baseline"])
        self.assertGreater(sdata["scenario"]["hazardScore"], sdata["baseline"]["hazardScore"])
        self.assertGreater(sdata["hazardDelta"], 0)

        # Verify SQLite observations and snapshots were NOT modified by scenario
        obs_after = len(self.db.list_weather_observations("kodagu", limit=500))
        tl_after = len(self.db.list_dynamic_risk_timeline("kodagu", limit=100))
        self.assertEqual(obs_before, obs_after)
        self.assertEqual(tl_before, tl_after)
        client.close()


if __name__ == "__main__":
    unittest.main()
