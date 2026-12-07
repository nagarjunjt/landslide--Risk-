"""Application configuration and constants for GeoRisk."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
FRONTEND_DIST_DIR = FRONTEND_DIR / "dist"
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "georisk.db"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_GRID_SIZE = 15
MAX_REQUEST_BODY_BYTES = 10 * 1024 * 1024  # 10 MB

RISK_COLORS = {
    "Very Low": "#15803d",
    "Low": "#84cc16",
    "Moderate": "#eab308",
    "High": "#f97316",
    "Very High": "#dc2626",
}

DEFAULT_WEIGHTS = {
    "slope": 0.30,
    "rainfall": 0.20,
    "lulc": 0.15,
    "geology": 0.15,
    "soil": 0.10,
    "drainage": 0.10,
}

DEFAULT_THRESHOLDS = {
    "rainMm": 65.0,
    "riskScore": 0.70,
}

FACTOR_KEYS = ["slope", "rainfall", "lulc", "geology", "soil", "drainage"]

MONSOON_DEMO_RAIN = {
    "current24h": 86.0,
    "soilMoisturePct": 44.5,
    "tempC": 20.4,
    "dailyLabels": ["D-3", "D-2", "D-1", "Today", "D+1", "D+2", "D+3"],
    "dailyValues": [42.5, 64.2, 78.4, 86.0, 94.0, 71.5, 53.0],
}

# Versioned Dynamic Risk Model default configuration (explicitly uncalibrated)
DEFAULT_DYNAMIC_MODEL_CONFIG = {
    "model_name": "dynamic_landslide_risk",
    "model_version": "1.0.0",
    "calibrated": False,
    "calibration_note": "Uncalibrated baseline heuristic weights/thresholds — not statistically calibrated probabilities.",
    "combination_method": "multiplicative",
    "rainfall_windows_hours": [1, 3, 6, 12, 24, 48, 72, 168, 360],
    "antecedent_window_days": 7,
    "forecast_horizons_hours": [6, 12, 24, 48],
    "rainfall_weight": 0.65,
    "soil_moisture_weight": 0.35,
    "rainfall_saturation_mm": {
        "h24": 120.0,
        "h72": 240.0,
        "h168": 380.0,
    },
    "risk_thresholds": {
        "low": 0.25,
        "moderate": 0.45,
        "high": 0.65,
        "very_high": 0.85,
    },
    "alert_hysteresis": 0.04,
    "stale_after_minutes": 180,
    "minimum_data_confidence": 0.50,
}

# Experimental Intensity-Duration & Rolling Rainfall Thresholds (clearly marked uncalibrated)
DEFAULT_RAINFALL_THRESHOLDS = [
    {
        "region": "Western Ghats (Experimental)",
        "threshold_type": "intensity_duration",
        "parameters": {"a": 14.8, "b": 0.48, "formula": "I = a * D^(-b)"},
        "units": "mm/h vs hours",
        "source": "Literature baseline (uncalibrated for local cells)",
        "calibration_method": "uncalibrated",
        "calibration_dataset": "none",
        "validity_period": "monsoon_experimental",
        "model_version": "1.0.0",
        "calibrated": False,
    },
    {
        "region": "Himalayas (Experimental)",
        "threshold_type": "intensity_duration",
        "parameters": {"a": 12.2, "b": 0.45, "formula": "I = a * D^(-b)"},
        "units": "mm/h vs hours",
        "source": "Literature baseline (uncalibrated for local cells)",
        "calibration_method": "uncalibrated",
        "calibration_dataset": "none",
        "validity_period": "monsoon_experimental",
        "model_version": "1.0.0",
        "calibrated": False,
    },
    {
        "region": "Default Rolling 24h/72h (Experimental)",
        "threshold_type": "rolling_accumulation",
        "parameters": {"rain_24h_mm": 65.0, "rain_72h_mm": 150.0, "antecedent_7d_mm": 250.0},
        "units": "mm",
        "source": "Application baseline",
        "calibration_method": "uncalibrated",
        "calibration_dataset": "none",
        "validity_period": "all_seasons_experimental",
        "model_version": "1.0.0",
        "calibrated": False,
    },
]


def get_admin_token() -> str:
    return os.environ.get("GEORISK_ADMIN_TOKEN", "").strip()


def is_scheduler_enabled() -> bool:
    return os.environ.get("GEORISK_ENABLE_SCHEDULER", "1").strip().lower() in ("1", "true", "yes")


def get_refresh_interval_sec() -> int:
    try:
        return max(60, int(os.environ.get("GEORISK_REFRESH_INTERVAL_SEC", "900")))
    except ValueError:
        return 900


def get_gemini_api_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


def get_gemini_model() -> str:
    return os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"

