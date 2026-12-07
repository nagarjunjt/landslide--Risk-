"""Pydantic v2 request and validation schemas for GeoRisk FastAPI backend."""

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, model_validator


class AnalyzeStudyAreaRequest(BaseModel):
    id: Optional[str] = None
    presetId: Optional[str] = None
    name: Optional[str] = Field(default=None, max_length=200)
    source: Optional[str] = Field(default=None, max_length=100)
    geojson: Optional[dict[str, Any]] = None
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    radiusKm: Optional[float] = Field(default=12.0, gt=0.1, le=500.0)
    baseElev: Optional[float] = Field(default=750.0, ge=-500.0, le=9000.0)
    reliefScale: Optional[float] = Field(default=650.0, gt=0.0, le=9000.0)
    hotspots: Optional[list[dict[str, Any]]] = None


class ThresholdsPayload(BaseModel):
    rainMm: float = Field(default=65.0, ge=0.0, le=2000.0)
    riskScore: float = Field(default=0.70, ge=0.05, le=1.0)


class AhpConfigRequest(BaseModel):
    weights: Optional[dict[str, float]] = None
    thresholds: Optional[ThresholdsPayload] = None


class WeatherModeRequest(BaseModel):
    weatherMode: Literal["demo", "live"]


class InventoryCreateRequest(BaseModel):
    studyAreaId: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=200)
    region: str = Field(default="Field Survey", max_length=120)
    date: Optional[str] = Field(default=None, max_length=32)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    slope: float = Field(..., ge=0.0, le=90.0)
    rain: float = Field(..., ge=0.0, le=5000.0)
    severity: Literal["Low", "Moderate", "High", "Very High"] = "High"
    notes: str = Field(default="", max_length=1000)


class InventoryUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    region: Optional[str] = Field(default=None, max_length=120)
    date: Optional[str] = Field(default=None, max_length=32)
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    slope: Optional[float] = Field(default=None, ge=0.0, le=90.0)
    rain: Optional[float] = Field(default=None, ge=0.0, le=5000.0)
    severity: Optional[Literal["Low", "Moderate", "High", "Very High"]] = None
    notes: Optional[str] = Field(default=None, max_length=1000)


class RiskThresholdsSchema(BaseModel):
    low: float = Field(default=0.25, gt=0.0, lt=1.0)
    moderate: float = Field(default=0.45, gt=0.0, lt=1.0)
    high: float = Field(default=0.65, gt=0.0, lt=1.0)
    very_high: float = Field(default=0.85, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_ordering(self):
        if not (self.low < self.moderate < self.high < self.very_high):
            raise ValueError("risk_thresholds must satisfy low < moderate < high < very_high")
        return self


class DynamicModelConfigRequest(BaseModel):
    model_name: str = Field(default="dynamic_landslide_risk", min_length=1, max_length=100)
    model_version: str = Field(..., min_length=1, max_length=32)
    calibrated: bool = False
    calibration_note: str = Field(default="Uncalibrated configuration", max_length=300)
    combination_method: Literal["multiplicative", "weighted_linear"] = "multiplicative"
    rainfall_windows_hours: list[int] = Field(default_factory=lambda: [1, 3, 6, 12, 24, 48, 72, 168, 360])
    antecedent_window_days: int = Field(default=7, ge=1, le=30)
    forecast_horizons_hours: list[int] = Field(default_factory=lambda: [6, 12, 24, 48])
    rainfall_weight: float = Field(default=0.65, ge=0.0, le=1.0)
    soil_moisture_weight: float = Field(default=0.35, ge=0.0, le=1.0)
    rainfall_saturation_mm: dict[str, float] = Field(
        default_factory=lambda: {"h24": 120.0, "h72": 240.0, "h168": 380.0}
    )
    risk_thresholds: RiskThresholdsSchema = Field(default_factory=RiskThresholdsSchema)
    alert_hysteresis: float = Field(default=0.04, ge=0.0, le=0.20)
    stale_after_minutes: int = Field(default=180, ge=15, le=1440)
    minimum_data_confidence: float = Field(default=0.50, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def normalize_weights(self):
        total = self.rainfall_weight + self.soil_moisture_weight
        if total <= 0:
            raise ValueError("rainfall_weight + soil_moisture_weight must be > 0")
        self.rainfall_weight = round(self.rainfall_weight / total, 4)
        self.soil_moisture_weight = round(1.0 - self.rainfall_weight, 4)
        return self


class ScenarioRequest(BaseModel):
    studyAreaId: Optional[str] = None
    horizonHours: Literal[0, 6, 12, 24, 48] = 0
    windowHours: Literal[24, 72, 168] = 24
    rainfallDeltaMm: float = Field(default=30.0, ge=-200.0, le=500.0)
    soilMoistureDeltaPct: float = Field(default=0.0, ge=-50.0, le=50.0)
    intensityProfile: Literal["uniform", "front_loaded", "peak_burst"] = "uniform"
    sampleId: Optional[str] = Field(default=None, max_length=64)
    label: Optional[str] = Field(default=None, max_length=120)


class AssistantChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    studyAreaId: Optional[str] = None
    horizonHours: Literal[0, 6, 12, 24, 48] = 0
    selectedCellId: Optional[int] = Field(default=None, ge=0, le=500)


class MapActionPayload(BaseModel):
    type: Literal[
        "fly_to_location",
        "select_study_area",
        "select_risk_cell",
        "set_forecast_horizon",
        "set_map_layer",
        "highlight_returned_cells",
        "compare_snapshots",
    ]
    params: dict[str, Any] = Field(default_factory=dict)


class AhpMatrixRequest(BaseModel):
    criteria: list[str] = Field(..., min_length=1, max_length=10)
    matrix: list[list[float]]
    crThreshold: float = Field(default=0.10, gt=0.0, le=0.50)
    allowInconsistentOverride: bool = False
    modelVersion: Optional[str] = Field(default=None, max_length=32)

