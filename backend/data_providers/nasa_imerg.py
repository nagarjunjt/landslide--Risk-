"""NASA GPM IMERG satellite precipitation provider adapter."""

import os

from .base import BaseWeatherProvider, ProviderResult


class NasaImergProvider(BaseWeatherProvider):
    """
    Adapter for NASA GPM IMERG Late/Early Run (~0.1 deg, 30-min, ~4h latency).

    Requires NASA Earthdata credentials (GEORISK_NASA_EARTHDATA_TOKEN) to access
    GES DISC OPeNDAP / HTTPS granules. Never fabricates satellite rainfall data.
    """

    name = "nasa_imerg"

    def __init__(self):
        self.token = os.environ.get("GEORISK_NASA_EARTHDATA_TOKEN", "").strip()

    def fetch(self, lat: float, lng: float, past_days: int = 15, forecast_days: int = 3) -> ProviderResult:
        if not self.token:
            return ProviderResult(
                provider_name=self.name,
                ok=False,
                status="auth_required",
                error="GEORISK_NASA_EARTHDATA_TOKEN not configured; NASA GPM IMERG requires Earthdata authentication.",
                metadata={
                    "product": "GPM_3IMERGHHE / GPM_3IMERGHHL",
                    "spatial_resolution_deg": 0.1,
                    "typical_latency_hours": 4.0,
                    "note": "Observations only (no forecast).",
                },
            )
        return ProviderResult(
            provider_name=self.name,
            ok=False,
            status="unavailable",
            error="NASA GPM IMERG HDF5/OPeNDAP granule parser not enabled in lightweight runtime.",
            metadata={"product": "GPM_3IMERGHHE"},
        )
