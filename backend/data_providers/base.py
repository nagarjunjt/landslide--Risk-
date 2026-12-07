"""Base abstractions and normalized UTC data structures for weather providers."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class WeatherObservation:
    lat: float
    lng: float
    obs_time_utc: str
    retrieved_at_utc: str
    rainfall_mm: Optional[float]
    rainfall_intensity_mmh: Optional[float]
    soil_moisture_pct: Optional[float]
    temp_c: Optional[float]
    source: str
    product: str
    units: str = "mm,%,C"
    quality_status: str = "valid"

    def to_dict(self) -> dict[str, Any]:
        return {
            "lat": self.lat,
            "lng": self.lng,
            "obs_time_utc": self.obs_time_utc,
            "retrieved_at_utc": self.retrieved_at_utc,
            "rainfall_mm": self.rainfall_mm,
            "rainfall_intensity_mmh": self.rainfall_intensity_mmh,
            "soil_moisture_pct": self.soil_moisture_pct,
            "temp_c": self.temp_c,
            "source": self.source,
            "product": self.product,
            "units": self.units,
            "quality_status": self.quality_status,
        }


@dataclass
class WeatherForecast:
    lat: float
    lng: float
    init_time_utc: str
    valid_time_utc: str
    horizon_hours: int
    forecast_model: str
    precip_mm: Optional[float]
    soil_moisture_pct: Optional[float]
    temp_c: Optional[float]
    source: str
    retrieved_at_utc: str
    quality_status: str = "valid"

    def to_dict(self) -> dict[str, Any]:
        return {
            "lat": self.lat,
            "lng": self.lng,
            "init_time_utc": self.init_time_utc,
            "valid_time_utc": self.valid_time_utc,
            "horizon_hours": self.horizon_hours,
            "forecast_model": self.forecast_model,
            "precip_mm": self.precip_mm,
            "soil_moisture_pct": self.soil_moisture_pct,
            "temp_c": self.temp_c,
            "source": self.source,
            "retrieved_at_utc": self.retrieved_at_utc,
            "quality_status": self.quality_status,
        }


@dataclass
class ProviderResult:
    provider_name: str
    ok: bool
    status: str  # "ok", "error", "rate_limited", "timeout", "auth_required", "unavailable"
    observations: list[WeatherObservation] = field(default_factory=list)
    forecasts: list[WeatherForecast] = field(default_factory=list)
    latency_ms: Optional[int] = None
    error: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseWeatherProvider(ABC):
    """Abstract interface for environmental observation and forecast providers."""

    name: str = "base"

    @abstractmethod
    def fetch(self, lat: float, lng: float, past_days: int = 15, forecast_days: int = 3) -> ProviderResult:
        """Fetch normalized UTC observations and forecasts for (lat, lng)."""
