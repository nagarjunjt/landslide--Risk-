"""Weather data provider registry."""

from .base import BaseWeatherProvider, ProviderResult
from .imd import ImdProvider
from .nasa_imerg import NasaImergProvider
from .open_meteo import OpenMeteoProvider


class ProviderRegistry:
    """Registry decoupling the risk engine from specific external weather APIs."""

    def __init__(self, providers: list[BaseWeatherProvider] | None = None):
        if providers is None:
            providers = [OpenMeteoProvider(), NasaImergProvider(), ImdProvider()]
        self._providers: dict[str, BaseWeatherProvider] = {p.name: p for p in providers}

    def list_names(self) -> list[str]:
        return list(self._providers.keys())

    def get(self, name: str) -> BaseWeatherProvider | None:
        return self._providers.get(name)

    def fetch_best(
        self,
        lat: float,
        lng: float,
        *,
        past_days: int = 15,
        forecast_days: int = 3,
        preferred_order: list[str] | None = None,
    ) -> tuple[ProviderResult | None, list[ProviderResult]]:
        """Query providers in priority order, returning first successful result and all attempts."""
        order = preferred_order or ["open_meteo", "nasa_imerg", "imd"]
        attempts: list[ProviderResult] = []
        best: ProviderResult | None = None
        for name in order:
            prov = self._providers.get(name)
            if not prov:
                continue
            res = prov.fetch(lat, lng, past_days=past_days, forecast_days=forecast_days)
            attempts.append(res)
            if res.ok and best is None:
                best = res
        return best, attempts
