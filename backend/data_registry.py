"""Data-source registry, provenance classification, and uncertainty/sensitivity analysis."""

from datetime import datetime, timezone
from typing import Any

from .ahp_engine import DEFAULT_STATIC_CRITERIA, compute_ahp
from .weighted_overlay import classify_susceptibility_score, run_weighted_overlay


def build_data_source_registry(
    study_area: dict[str, Any],
    dynamic_snapshot: dict[str, Any] | None = None,
    inventory: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """
    Return a transparent, auditable registry of every input dataset used for a study area,
    explicitly distinguishing Observed, Remotely Sensed, Modelled, Derived, Interpolated,
    Proxy, and Missing/Synthetic data.
    """
    dem_live = bool(study_area.get("demLive"))
    weather_live = bool(study_area.get("weatherLive"))
    grid_size = len(study_area.get("demGrid") or [])
    area_km2 = study_area.get("areaKm2", 0)
    updated_at = study_area.get("updatedAt") or datetime.now(timezone.utc).isoformat()
    wx_time = (dynamic_snapshot or {}).get("validTimeUtc") or updated_at

    registry = [
        {
            "id": "dem_elevation",
            "datasetName": "Copernicus DEM GLO-90 (via Open-Meteo Elevation API)"
            if dem_live
            else "Deterministic Topographic Elevation Fallback (Synthetic)",
            "provider": "European Space Agency / Open-Meteo" if dem_live else "GeoRisk Internal Fallback",
            "endpointOrUrl": "https://api.open-meteo.com/v1/elevation" if dem_live else "internal://synthetic_elevations",
            "acquisitionDate": updated_at,
            "observationPeriod": "Static DEM (~2011-2015 TanDEM-X mission)",
            "spatialResolution": f"90 m source sampled onto {grid_size}-cell study-area grid"
            if dem_live
            else f"Synthetic relief fallback ({grid_size}-cell grid; NOT real DEM)",
            "temporalResolution": "Static",
            "crs": "EPSG:4326 (WGS84)",
            "coverage": study_area.get("name", "Study Area"),
            "processingMethod": "Point sampling at cell centers + NumPy 2D finite-difference terrain derivatives",
            "dataCategory": "Remotely Sensed" if dem_live else "Missing / Synthetic Fallback",
            "licenseOrRestrictions": "Copernicus DEM License (free/open)" if dem_live else "Synthetic fallback only",
            "qualityAndLimitations": (
                f"Source is 90m DEM, but effective analysis resolution is governed by {area_km2} km2 / {max(1, grid_size)}-cell grid spacing."
                if dem_live
                else "Real DEM API was unreachable at ingestion time; elevations are synthetic approximations."
            ),
        },
        {
            "id": "terrain_derivatives",
            "datasetName": "Terrain Conditioning Factors (Slope, Aspect, Curvature, TWI, TRI, Relief, Convergence)",
            "provider": "GeoRisk Raster GIS Engine",
            "endpointOrUrl": "internal://backend/raster_gis.py",
            "acquisitionDate": updated_at,
            "observationPeriod": "Derived from active DEM grid",
            "spatialResolution": f"{max(1, grid_size)}-cell grid aligned to study area",
            "temporalResolution": "Static",
            "crs": "EPSG:4326 -> local WGS84 metric finite differences",
            "coverage": study_area.get("name", "Study Area"),
            "processingMethod": "NumPy 2D central/forward finite differences (3x3 neighborhood)",
            "dataCategory": "Derived",
            "licenseOrRestrictions": "Internal computation",
            "qualityAndLimitations": "Macro-scale grid spacing smooths steep local scarps and gullies compared to sub-30m DEMs.",
        },
        {
            "id": "rainfall_and_soil",
            "datasetName": "Open-Meteo Weather & Soil Moisture (IFS/ERA5-Land)"
            if weather_live
            else "Monsoon Demo Weather Baseline (Static Fallback)",
            "provider": "Open-Meteo / ECMWF" if weather_live else "GeoRisk Demo Baseline",
            "endpointOrUrl": "https://api.open-meteo.com/v1/forecast" if weather_live else "internal://MONSOON_DEMO_RAIN",
            "acquisitionDate": wx_time,
            "observationPeriod": "Past 15 days + 48h forecast (hourly)",
            "spatialResolution": "~9-25 km NWP grid, spatially IDW-interpolated across study-area sample points",
            "temporalResolution": "1 hour",
            "crs": "EPSG:4326",
            "coverage": study_area.get("name", "Study Area"),
            "processingMethod": "Multi-point spatial sampling + IDW (p=2) cell interpolation + rolling accumulation (1h..360h)",
            "dataCategory": "Modelled / Interpolated" if weather_live else "Missing / Demo Fallback",
            "licenseOrRestrictions": "CC BY 4.0 (Open-Meteo)",
            "qualityAndLimitations": (
                "0-7cm soil moisture is NWP-modelled (not in-situ tensiometer gauge); IDW interpolates between sparse sample points."
                if weather_live
                else "Using static demo weather values; live meteorological refresh required for current conditions."
            ),
        },
        {
            "id": "lulc_proxy",
            "datasetName": "Land Use / Land Cover Proxy (Elevation-Slope Heuristic)",
            "provider": "GeoRisk Weighted Overlay Proxy",
            "endpointOrUrl": "internal://backend/weighted_overlay.py#standardize_lulc_proxy",
            "acquisitionDate": updated_at,
            "observationPeriod": "N/A (heuristic proxy)",
            "spatialResolution": f"{max(1, grid_size)}-cell grid",
            "temporalResolution": "Static",
            "crs": "EPSG:4326",
            "coverage": study_area.get("name", "Study Area"),
            "processingMethod": "Topographic proxy in absence of verified NRSC/Bhuvan or ESA WorldCover raster",
            "dataCategory": "Proxy",
            "licenseOrRestrictions": "Heuristic proxy — NOT verified field or satellite LULC",
            "qualityAndLimitations": "No direct NRSC/ESA WorldCover raster is ingested; explicitly flagged as a proxy criterion.",
        },
        {
            "id": "geology_proxy",
            "datasetName": "Macrostrat v2 Geological Map Units (CC-BY 4.0)"
            if any(c.get("geologySource") == "Macrostrat v2 (CC-BY 4.0)" for c in (study_area.get("demGrid") or []))
            else "Lithology / Geology Proxy (Relief-Gradient Heuristic)",
            "provider": "Macrostrat / University of Wisconsin-Madison"
            if any(c.get("geologySource") == "Macrostrat v2 (CC-BY 4.0)" for c in (study_area.get("demGrid") or []))
            else "GeoRisk Weighted Overlay Proxy",
            "endpointOrUrl": "https://macrostrat.org/api/v2/geologic_units/map"
            if any(c.get("geologySource") == "Macrostrat v2 (CC-BY 4.0)" for c in (study_area.get("demGrid") or []))
            else "internal://backend/weighted_overlay.py#standardize_geology_proxy",
            "acquisitionDate": updated_at,
            "observationPeriod": "Compiled geological map polygons"
            if any(c.get("geologySource") == "Macrostrat v2 (CC-BY 4.0)" for c in (study_area.get("demGrid") or []))
            else "N/A (heuristic proxy)",
            "spatialResolution": f"Anchor-mapped onto {max(1, grid_size)}-cell grid"
            if any(c.get("geologySource") == "Macrostrat v2 (CC-BY 4.0)" for c in (study_area.get("demGrid") or []))
            else f"{max(1, grid_size)}-cell grid",
            "temporalResolution": "Static",
            "crs": "EPSG:4326",
            "coverage": study_area.get("name", "Study Area"),
            "processingMethod": "16-point Macrostrat v2 spatial lattice + nearest-anchor unit assignment"
            if any(c.get("geologySource") == "Macrostrat v2 (CC-BY 4.0)" for c in (study_area.get("demGrid") or []))
            else "Topographic proxy in absence of verified GSI Bhukosh lithology/lineament vectors",
            "dataCategory": "Observed / Mapped Unit"
            if any(c.get("geologySource") == "Macrostrat v2 (CC-BY 4.0)" for c in (study_area.get("demGrid") or []))
            else "Proxy",
            "licenseOrRestrictions": "CC-BY 4.0 (Macrostrat)"
            if any(c.get("geologySource") == "Macrostrat v2 (CC-BY 4.0)" for c in (study_area.get("demGrid") or []))
            else "Heuristic proxy — NOT verified GSI geological map",
            "qualityAndLimitations": "Regional-scale Macrostrat compilation; local fault/lineament detail may be absent."
            if any(c.get("geologySource") == "Macrostrat v2 (CC-BY 4.0)" for c in (study_area.get("demGrid") or []))
            else "GSI Bhukosh lithology requires manual/authenticated shapefile ingestion; explicitly flagged as a proxy.",
        },
        {
            "id": "landslide_inventory",
            "datasetName": "Study-Area Landslide Inventory",
            "provider": "GeoRisk SQLite Inventory Store",
            "endpointOrUrl": "internal://inventory_events",
            "acquisitionDate": updated_at,
            "observationPeriod": f"{len(inventory or [])} recorded events",
            "spatialResolution": "Point coordinates (WGS84)",
            "temporalResolution": "Event-based",
            "crs": "EPSG:4326",
            "coverage": study_area.get("name", "Study Area"),
            "processingMethod": "Direct spatial point-in-cell lookup",
            "dataCategory": "Observed" if any(
                "DEM Hotspot" not in str(e.get("name", "")) for e in (inventory or [])
            ) and len(inventory or []) > 0 else "Missing / Unverified",
            "licenseOrRestrictions": "User/preset curated records",
            "qualityAndLimitations": (
                "Includes auto-generated DEM hotspots or fewer than 20 verified historical events; insufficient for dependable statistical validation."
                if len([e for e in (inventory or []) if "DEM Hotspot" not in str(e.get("name", ""))]) < 20
                else "Point inventory without mapped landslide scarp/depletion polygons."
            ),
        },
    ]
    return registry


def compute_uncertainty_and_sensitivity(
    study_area: dict[str, Any],
    ahp_config: dict[str, Any],
    validation_result: dict[str, Any],
    dynamic_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Report explicit data completeness, effective resolution, data age, proxy criteria,
    validation status, known limitations, and AHP weight/threshold sensitivity analysis.
    """
    dem_grid = study_area.get("demGrid") or []
    inside_cells = [c for c in dem_grid if c.get("inside", True)]
    complete_cells = [c for c in inside_cells if not c.get("incomplete", False) and c.get("susceptibilityScore") is not None]
    completeness_pct = round((len(complete_cells) / max(1, len(inside_cells))) * 100.0, 1)

    area_km2 = float(study_area.get("areaKm2") or 0)
    cell_count = max(1, len(inside_cells))
    approx_cell_km2 = area_km2 / cell_count if area_km2 > 0 else 0.0
    approx_cell_m = round((approx_cell_km2 * 1_000_000.0) ** 0.5) if approx_cell_km2 > 0 else None

    # Static raster cell spacing vs coarse weather NWP input resolution
    weather_res_m = 9000 if study_area.get("weatherLive") else None
    effective_res_m = max(approx_cell_m or 1000, weather_res_m or 1000)

    has_macrostrat = any(c.get("geologySource") == "Macrostrat v2 (CC-BY 4.0)" for c in dem_grid)
    proxy_criteria = [
        c["key"] for c in (ahp_config.get("criteria") or DEFAULT_STATIC_CRITERIA) if c.get("is_proxy")
    ]
    if not proxy_criteria:
        proxy_criteria = ["lulc_proxy", "geology_proxy"]
    if has_macrostrat and "geology_proxy" in proxy_criteria:
        proxy_criteria = [k for k in proxy_criteria if k != "geology_proxy"]

    # Sensitivity analysis: perturb top-weighted criterion by +/- 15% (renormalized) and check class flip rate
    base_weights = dict(ahp_config.get("weights") or {})
    if not base_weights:
        base_weights = compute_ahp(
            [c["key"] for c in DEFAULT_STATIC_CRITERIA],
            ahp_config.get("pairwiseMatrix") or [[1]],
        )["weights"]

    top_key = max(base_weights, key=lambda k: base_weights[k]) if base_weights else "slope"
    weight_flip_pct = 0.0
    threshold_flip_pct = 0.0

    if complete_cells and base_weights:
        base_classes = {
            c["id"]: c.get("susceptibilityClass") or classify_susceptibility_score(c["susceptibilityScore"])
            for c in complete_cells
        }
        # Perturb top weight +15%
        perturbed = dict(base_weights)
        perturbed[top_key] = perturbed[top_key] * 1.15
        tot = sum(perturbed.values()) or 1.0
        perturbed = {k: v / tot for k, v in perturbed.items()}

        # Compute perturbed scores in memory without mutating study_area cells
        import copy
        temp_cells = copy.deepcopy(complete_cells)
        run_weighted_overlay(temp_cells, study_area.get("demStats") or {}, perturbed, model_version=ahp_config.get("modelVersion", "ahp-wo-1.0.0"))
        flips_w = sum(
            1 for c in temp_cells
            if (c.get("susceptibilityClass") or "") != base_classes.get(c["id"])
        )
        weight_flip_pct = round((flips_w / len(complete_cells)) * 100.0, 1)

        # Threshold sensitivity (+0.05 shift on classification cutoffs)
        flips_t = 0
        for c in complete_cells:
            s = float(c["susceptibilityScore"])
            shifted_cls = classify_susceptibility_score(max(0.0, min(1.0, s - 0.05)))
            if shifted_cls != base_classes.get(c["id"]):
                flips_t += 1
        threshold_flip_pct = round((flips_t / len(complete_cells)) * 100.0, 1)

    limitations = []
    if not study_area.get("demLive"):
        limitations.append("DEM elevation uses deterministic synthetic fallback (Open-Meteo Elevation unavailable).")
    if not study_area.get("weatherLive"):
        limitations.append("Weather inputs use static demo baseline rather than live Open-Meteo observations.")
    if proxy_criteria:
        limitations.append(f"Proxy criteria active ({', '.join(proxy_criteria)}); no direct GSI lithology or NRSC LULC raster ingested.")
    if not validation_result.get("available"):
        limitations.append("Model validation unavailable — insufficient verified landslide inventory.")
    limitations.append("Dynamic hazard H(x,t) is an uncalibrated index, not a statistical failure probability.")

    return {
        "dataCompletenessPct": completeness_pct,
        "completeCells": len(complete_cells),
        "totalInsideCells": len(inside_cells),
        "gridCellSizeApproxM": approx_cell_m,
        "staticRasterResolutionM": approx_cell_m,
        "weatherInputResolutionM": weather_res_m,
        "effectiveModelResolutionM": effective_res_m,
        "weatherDataAgeMinutes": (dynamic_snapshot or {}).get("dataAgeMinutes"),
        "weatherConfidenceCategory": (dynamic_snapshot or {}).get("confidenceCategory", "Unavailable"),
        "proxyCriteria": proxy_criteria,
        "validationAvailable": bool(validation_result.get("available")),
        "validationStatus": validation_result.get("statusMessage"),
        "modelVersion": ahp_config.get("modelVersion", "ahp-wo-1.0.0"),
        "calibrated": False,
        "sensitivityAnalysis": {
            "perturbedCriterion": top_key,
            "weightPerturbationPct": 15.0,
            "cellsChangingClassOnWeightShiftPct": weight_flip_pct,
            "thresholdShift": 0.05,
            "cellsChangingClassOnThresholdShiftPct": threshold_flip_pct,
        },
        "knownLimitations": limitations,
    }
