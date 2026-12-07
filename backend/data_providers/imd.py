"""India Meteorological Department (IMD) official warning & forecast adapter."""

from .base import BaseWeatherProvider, ProviderResult


class ImdProvider(BaseWeatherProvider):
    """
    Clean interface for India Meteorological Department (https://mausam.imd.gov.in/).

    IMD does not provide an unrestricted public JSON API for automated district-level
    nowcasts/warnings without official API onboarding/whitelisting. This adapter
    reports status='unavailable' and never scrapes protected portals or fabricates
    official warnings.
    """

    name = "imd"

    def fetch(self, lat: float, lng: float, past_days: int = 15, forecast_days: int = 3) -> ProviderResult:
        return ProviderResult(
            provider_name=self.name,
            ok=False,
            status="unavailable",
            error="Official IMD API access requires institutional onboarding/whitelisting; no public unauthenticated API.",
            metadata={
                "portal": "https://mausam.imd.gov.in/",
                "official_warnings_available": False,
            },
        )
