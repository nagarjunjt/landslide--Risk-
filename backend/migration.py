"""Safe, non-destructive migration and reanalysis of legacy 7x7 study areas to the 15x15 raster pipeline."""

from typing import Any

from .config import DEFAULT_GRID_SIZE
from .external_apis import fetch_copernicus_dem, fetch_macrostrat_geology
from .gis_engine import (
    build_grid_cells,
    compute_polygon_area_km2,
    compute_susceptibility,
    populate_dem_slopes,
    synthetic_elevations,
)
from .presets import PRESET_BY_ID


def is_legacy_study_area(area: dict[str, Any]) -> bool:
    """Return True if a regional study area still uses a legacy grid (< 15x15) or lacks rasterMeta."""
    if not area:
        return False
    area_km2 = float(area.get("areaKm2") or 0)
    target_n = 9 if area_km2 >= 100_000 else DEFAULT_GRID_SIZE
    expected_cells = target_n * target_n
    dem_grid = area.get("demGrid") or []
    dem_stats = area.get("demStats") or {}
    if len(dem_grid) < expected_cells:
        return True
    if "rasterMeta" not in dem_stats:
        return True
    return False


def find_legacy_study_areas(db) -> list[dict[str, Any]]:
    """List all persisted study areas requiring migration/reanalysis."""
    legacy = []
    for item in db.list_study_areas():
        full = db.get_study_area(item["id"])
        if full and is_legacy_study_area(full):
            legacy.append({
                "id": full["id"],
                "name": full["name"],
                "currentCellCount": len(full.get("demGrid") or []),
                "areaKm2": full.get("areaKm2"),
                "hasRasterMeta": "rasterMeta" in (full.get("demStats") or {}),
            })
    return legacy


def migrate_study_area(
    db,
    area_id: str,
    *,
    allow_external_network: bool = True,
    pipeline=None,
) -> dict[str, Any]:
    """
    Recompute a persisted study area using the current raster GIS + Terrarium/Copernicus DEM +
    Macrostrat geology + AHP Weighted Overlay pipeline, preserving metadata, inventory,
    user config, and existing historical snapshots.
    """
    area = db.get_study_area(area_id)
    if not area:
        raise ValueError(f"Study area '{area_id}' not found.")

    geojson = area["geojson"]
    bbox = area["bbox"]
    centroid = area["centroid"]
    area_km2 = compute_polygon_area_km2(geojson)
    grid_size = 9 if area_km2 >= 100_000 else DEFAULT_GRID_SIZE

    cells, sample_lats, sample_lngs, d_lat, d_lng = build_grid_cells(geojson, bbox, grid_size=grid_size)

    elevs = None
    dem_live = False
    geo_meta = {"available": False}

    if allow_external_network:
        elevs, dem_live = fetch_copernicus_dem(sample_lats, sample_lngs)
        _, geo_meta = fetch_macrostrat_geology(cells)

    if not dem_live or not elevs:
        preset = PRESET_BY_ID.get(area.get("presetId") or area["id"]) or {}
        base_elev = preset.get("baseElev", 750)
        relief_scale = preset.get("reliefScale", 650)
        elevs = synthetic_elevations(cells, base_elev=base_elev, relief_scale=relief_scale)

    cells, dem_stats = populate_dem_slopes(cells, elevs, centroid, d_lat, d_lng, grid_size=grid_size)
    cfg = db.get_config()
    ahp_cfg = db.get_active_ahp_model_config()
    inv = db.list_inventory(area["id"])

    cells, computed = compute_susceptibility(
        cells,
        dem_stats,
        area_km2,
        area.get("liveWeather") or {},
        cfg["weatherMode"],
        cfg["weights"],
        cfg["thresholds"],
        inventory=inv,
        ahp_config=ahp_cfg,
    )

    updated = db.update_study_area_migration(
        area["id"],
        dem_live=dem_live,
        dem_grid=cells,
        dem_stats=dem_stats,
        area_km2=area_km2,
    )

    dynamic_updated = False
    if pipeline is not None and updated is not None:
        obs = db.list_weather_observations(area["id"], limit=10)
        if obs:
            pipeline.recalculate_only(updated)
            dynamic_updated = True

    return {
        "id": area["id"],
        "name": area["name"],
        "previousCells": len(area.get("demGrid") or []),
        "newCells": len(cells),
        "gridSize": grid_size,
        "demLive": dem_live,
        "geologyMapped": bool(geo_meta.get("available")),
        "geologySampleUnit": geo_meta.get("sampleUnit"),
        "ahpModelVersion": ahp_cfg.get("modelVersion"),
        "dynamicRecalculated": dynamic_updated,
        "compositeScore": computed.get("compositeScore"),
    }


def migrate_all_legacy_study_areas(
    db,
    *,
    allow_external_network: bool = True,
    pipeline=None,
) -> dict[str, Any]:
    """Safely migrate all legacy study areas in SQLite without deleting historical snapshots."""
    targets = find_legacy_study_areas(db)
    results = []
    for item in targets:
        res = migrate_study_area(
            db,
            item["id"],
            allow_external_network=allow_external_network,
            pipeline=pipeline,
        )
        results.append(res)
    return {
        "migratedCount": len(results),
        "results": results,
    }


if __name__ == "__main__":
    import json
    from .config import DB_PATH
    from .db import GeoRiskDatabase
    from .scheduler import DynamicPipelineRunner

    db = GeoRiskDatabase(db_path=DB_PATH)
    runner = DynamicPipelineRunner(db)
    report = migrate_all_legacy_study_areas(db, allow_external_network=True, pipeline=runner)
    print(json.dumps(report, indent=2))
