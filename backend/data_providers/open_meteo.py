"""Open-Meteo weather & soil moisture provider with TTL cache and UTC normalization."""

import json
import math
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Optional

from .base import BaseWeatherProvider, ProviderResult, WeatherForecast, WeatherObservation


def _to_finite_float(val) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _normalize_iso_utc(ts_str: str) -> str:
    """Convert Open-Meteo ISO timestamp (e.g. 2026-07-01T12:00) to strict UTC ISO-8601."""
    s = ts_str.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat(timespec="seconds")


class OpenMeteoProvider(BaseWeatherProvider):
    """Real-time & historical hourly precipitation, soil moisture, and forecast via Open-Meteo."""

    name = "open_meteo"

    def __init__(self, timeout_sec: float = 10.0, cache_ttl_sec: int = 300):
        self.timeout_sec = timeout_sec
        self.cache_ttl_sec = cache_ttl_sec
        self._cache: dict[tuple[float, float, int, int], tuple[float, ProviderResult]] = {}

    def _http_get_json(self, url: str) -> dict:
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "GeoRisk-Landslide-Intelligence/2.0 (Civil Engineering Web GIS)",
            },
        )
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def fetch(self, lat: float, lng: float, past_days: int = 15, forecast_days: int = 3) -> ProviderResult:
        cache_key = (round(lat, 3), round(lng, 3), int(past_days), int(forecast_days))
        now_mono = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and (now_mono - cached[0]) < self.cache_ttl_sec:
            return cached[1]

        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat:.4f}&longitude={lng:.4f}"
            "&hourly=precipitation,rain,soil_moisture_0_to_7cm,temperature_2m"
            f"&past_days={int(past_days)}&forecast_days={int(forecast_days)}&timezone=UTC"
        )

        t0 = time.perf_counter()
        try:
            data = self._http_get_json(url)
            latency_ms = round((time.perf_counter() - t0) * 1000)
            result = self.parse_response(lat, lng, data, latency_ms=latency_ms)
            if result.ok:
                self._cache[cache_key] = (now_mono, result)
            return result
        except urllib.error.HTTPError as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000)
            status = "rate_limited" if exc.code == 429 else "error"
            return ProviderResult(
                provider_name=self.name,
                ok=False,
                status=status,
                latency_ms=latency_ms,
                error=f"HTTP {exc.code}: {exc.reason}",
            )
        except TimeoutError as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000)
            return ProviderResult(
                provider_name=self.name,
                ok=False,
                status="timeout",
                latency_ms=latency_ms,
                error=str(exc) or "Request timed out",
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000)
            status = "timeout" if "timed out" in str(exc).lower() else "error"
            return ProviderResult(
                provider_name=self.name,
                ok=False,
                status=status,
                latency_ms=latency_ms,
                error=str(exc),
            )

    def parse_response(
        self,
        lat: float,
        lng: float,
        data: dict,
        *,
        now_utc: Optional[datetime] = None,
        latency_ms: Optional[int] = None,
    ) -> ProviderResult:
        if not isinstance(data, dict) or "hourly" not in data:
            return ProviderResult(
                provider_name=self.name,
                ok=False,
                status="error",
                latency_ms=latency_ms,
                error="Malformed Open-Meteo response: missing 'hourly' block",
            )

        hourly = data.get("hourly") or {}
        times = hourly.get("time") or []
        precips = hourly.get("precipitation") or []
        rains = hourly.get("rain") or []
        soils = hourly.get("soil_moisture_0_to_7cm") or []
        temps = hourly.get("temperature_2m") or []

        if not times:
            return ProviderResult(
                provider_name=self.name,
                ok=False,
                status="error",
                latency_ms=latency_ms,
                error="Open-Meteo returned empty hourly time series",
            )

        now_dt = now_utc or datetime.now(timezone.utc)
        retrieved_at_utc = now_dt.isoformat(timespec="seconds")
        init_time_utc = now_dt.replace(minute=0, second=0, microsecond=0).isoformat(timespec="seconds")

        observations: list[WeatherObservation] = []
        forecasts: list[WeatherForecast] = []

        for idx, raw_ts in enumerate(times):
            try:
                iso_utc = _normalize_iso_utc(raw_ts)
                ts_dt = datetime.fromisoformat(iso_utc)
            except Exception:
                continue

            p_val = _to_finite_float(precips[idx] if idx < len(precips) else None)
            if p_val is None:
                p_val = _to_finite_float(rains[idx] if idx < len(rains) else None)

            sm_raw = _to_finite_float(soils[idx] if idx < len(soils) else None)
            sm_pct = round(sm_raw * 100.0, 2) if sm_raw is not None else None
            temp_c = _to_finite_float(temps[idx] if idx < len(temps) else None)
            quality = "valid" if p_val is not None else "missing_precip"

            if ts_dt <= now_dt:
                observations.append(
                    WeatherObservation(
                        lat=lat,
                        lng=lng,
                        obs_time_utc=iso_utc,
                        retrieved_at_utc=retrieved_at_utc,
                        rainfall_mm=round(p_val, 3) if p_val is not None else None,
                        rainfall_intensity_mmh=round(p_val, 3) if p_val is not None else None,
                        soil_moisture_pct=sm_pct,
                        temp_c=round(temp_c, 2) if temp_c is not None else None,
                        source=self.name,
                        product="open_meteo_hourly",
                        quality_status=quality,
                    )
                )
            else:
                horizon_hours = max(1, round((ts_dt - now_dt).total_seconds() / 3600.0))
                forecasts.append(
                    WeatherForecast(
                        lat=lat,
                        lng=lng,
                        init_time_utc=init_time_utc,
                        valid_time_utc=iso_utc,
                        horizon_hours=horizon_hours,
                        forecast_model="open_meteo_best_match",
                        precip_mm=round(p_val, 3) if p_val is not None else None,
                        soil_moisture_pct=sm_pct,
                        temp_c=round(temp_c, 2) if temp_c is not None else None,
                        source=self.name,
                        retrieved_at_utc=retrieved_at_utc,
                        quality_status=quality,
                    )
                )

        return ProviderResult(
            provider_name=self.name,
            ok=True,
            status="ok",
            observations=observations,
            forecasts=forecasts,
            latency_ms=latency_ms,
            metadata={
                "elevation": data.get("elevation"),
                "generationtime_ms": data.get("generationtime_ms"),
                "obs_count": len(observations),
                "forecast_count": len(forecasts),
            },
        )
