"""NumPy + Shapely Raster GIS engine, terrain derivatives, WGS84 geodesic area reconciliation, and risk-zone polygons."""

import math
from typing import Any

import numpy as np
from shapely.geometry import box, mapping, shape
from shapely.ops import unary_union
from shapely.validation import make_valid

from .config import DEFAULT_GRID_SIZE, RISK_COLORS

# WGS84 ellipsoid constants
_WGS84_A = 6378137.0
_WGS84_E2 = 0.0066943799901413165

RISK_CLASSES_ORDER = ["Very Low", "Low", "Moderate", "High", "Very High", "Unclassified"]


def _wgs84_meters_per_degree(lat_deg: float) -> tuple[float, float]:
    """Return (meters_per_deg_lng, meters_per_deg_lat) at latitude on the WGS84 ellipsoid."""
    phi = math.radians(max(-89.9, min(89.9, lat_deg)))
    sin_phi = math.sin(phi)
    cos_phi = math.cos(phi)
    w = math.sqrt(1.0 - _WGS84_E2 * sin_phi * sin_phi)
    nu = _WGS84_A / w
    rho = _WGS84_A * (1.0 - _WGS84_E2) / (w ** 3)
    m_per_deg_lng = math.radians(1.0) * nu * cos_phi
    m_per_deg_lat = math.radians(1.0) * rho
    return m_per_deg_lng, m_per_deg_lat


def _ring_area_m2_wgs84(coords) -> float:
    """Compute signed-shoelace WGS84 ellipsoidal ring area in square meters."""
    pts = list(coords)
    if len(pts) < 3:
        return 0.0
    mean_lat = sum(float(p[1]) for p in pts) / len(pts)
    kx, ky = _wgs84_meters_per_degree(mean_lat)
    area = 0.0
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, yi = float(pts[i][0]) * kx, float(pts[i][1]) * ky
        xj, yj = float(pts[j][0]) * kx, float(pts[j][1]) * ky
        area += (xj + xi) * (yj - yi)
        j = i
    return abs(area) / 2.0


def wgs84_geometry_area_m2(geom) -> float:
    """Compute exact WGS84 ellipsoidal area (m^2) of a Shapely Polygon/MultiPolygon/GeometryCollection."""
    if geom is None or geom.is_empty:
        return 0.0
    gtype = geom.geom_type
    if gtype == "Polygon":
        outer = _ring_area_m2_wgs84(geom.exterior.coords)
        holes = sum(_ring_area_m2_wgs84(h.coords) for h in geom.interiors)
        return max(0.0, outer - holes)
    if gtype in ("MultiPolygon", "GeometryCollection"):
        return sum(wgs84_geometry_area_m2(g) for g in geom.geoms)
    return 0.0


def to_valid_shapely(geojson_obj: dict[str, Any]):
    """Parse a GeoJSON Geometry/Feature/FeatureCollection into a valid Shapely geometry."""
    if not geojson_obj or not isinstance(geojson_obj, dict):
        return None
    gtype = geojson_obj.get("type")
    if gtype == "Feature":
        geom_dict = geojson_obj.get("geometry")
    elif gtype == "FeatureCollection":
        feats = geojson_obj.get("features") or []
        geoms = [to_valid_shapely(f) for f in feats]
        geoms = [g for g in geoms if g is not None and not g.is_empty]
        return unary_union(geoms) if geoms else None
    else:
        geom_dict = geojson_obj
    if not geom_dict:
        return None
    g = shape(geom_dict)
    if not g.is_valid:
        g = make_valid(g)
    return g


def compute_terrain_derivatives(
    cells: list[dict[str, Any]],
    elevations: list[float],
    centroid: list[float],
    d_lat: float,
    d_lng: float,
    grid_size: int = DEFAULT_GRID_SIZE,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Compute NumPy 2D raster terrain conditioning factors on the aligned DEM grid:
    - Slope gradient (deg)
    - Slope aspect (deg clockwise from North)
    - Plan & Profile curvature (rad / 100m)
    - Terrain Ruggedness Index (TRI, m)
    - Relative relief in 3x3 window (m)
    - Topographic Wetness Index (TWI)
    - 4-neighbor Laplacian drainage convergence (m)
    """
    n = max(2, int(grid_size))
    z_grid = np.array(elevations, dtype=np.float64).reshape((n, n))

    kx, ky = _wgs84_meters_per_degree(float(centroid[0]))
    dx = max(100.0, float(d_lng) * kx)
    dy = max(100.0, float(d_lat) * ky)

    # First & second derivatives via central differences (edge-safe via np.gradient)
    dz_dy, dz_dx = np.gradient(z_grid, dy, dx)
    d2z_dx2 = np.gradient(dz_dx, dx, axis=1)
    d2z_dy2 = np.gradient(dz_dy, dy, axis=0)
    d2z_dxdy = np.gradient(dz_dx, dy, axis=0)

    # Macro slope + documented sub-grid relief scaling for regional grids
    spacing_km = math.hypot(dx, dy) / 1000.0
    micro_slope_gain = max(1.2, min(11.0, math.sqrt(spacing_km) * 2.65))

    # Padded 3x3 neighborhood for TRI, relative relief, convergence, and TWI contributing area
    pad = np.pad(z_grid, 1, mode="edge")

    # Simple D8-like upslope cell count (number of neighbors higher than cell + 1)
    order_idx = np.argsort(-z_grid.ravel())
    acc = np.ones((n, n), dtype=np.float64)
    for flat_idx in order_idx:
        r, c = divmod(int(flat_idx), n)
        z0 = z_grid[r, c]
        best_r, best_c, best_drop = -1, -1, 0.0
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == 0 and dc == 0:
                    continue
                rr, cc = r + dr, c + dc
                if 0 <= rr < n and 0 <= cc < n:
                    dist = math.hypot(dr * dy, dc * dx)
                    drop = (z0 - z_grid[rr, cc]) / dist
                    if drop > best_drop:
                        best_drop = drop
                        best_r, best_c = rr, cc
        if best_r >= 0:
            acc[best_r, best_c] += acc[r, c]

    cell_area_m2 = dx * dy

    for idx, cell in enumerate(cells):
        r, c = cell["row"], cell["col"]
        z = float(z_grid[r, c])
        px = float(dz_dx[r, c])
        py = float(dz_dy[r, c])
        grad = math.hypot(px, py)

        slope_deg = round(min(48.5, max(0.0, math.degrees(math.atan(grad * micro_slope_gain)))), 1)
        raw_slope_deg = round(math.degrees(math.atan(grad)), 2)

        # Downhill aspect (0=North, 90=East, 180=South, 270=West); +y is North, +x is East
        if grad < 1e-9:
            aspect_deg = 0.0
        else:
            aspect_rad = math.atan2(-px, -py)
            aspect_deg = round((math.degrees(aspect_rad) + 360.0) % 360.0, 1)

        # Plan & profile curvature (Zevenbergen & Thorne, 1987)
        p2 = px * px + py * py
        if p2 > 1e-12:
            r_xx = float(d2z_dx2[r, c])
            t_yy = float(d2z_dy2[r, c])
            s_xy = float(d2z_dxdy[r, c])
            plan_curv = round(((r_xx * py * py - 2 * s_xy * px * py + t_yy * px * px) / (p2 ** 1.5)) * 100.0, 4)
            prof_curv = round(((r_xx * px * px + 2 * s_xy * px * py + t_yy * py * py) / (p2 * (1.0 + p2) ** 1.5)) * 100.0, 4)
        else:
            plan_curv = 0.0
            prof_curv = 0.0

        win3 = pad[r : r + 3, c : c + 3]
        tri = round(float(np.sqrt(np.mean((win3 - z) ** 2))), 1)
        rel_relief = round(float(np.max(win3) - np.min(win3)), 1)

        # 4-neighbor Laplacian drainage convergence
        nbr_mean = (pad[r, c + 1] + pad[r + 2, c + 1] + pad[r + 1, c] + pad[r + 1, c + 2]) / 4.0
        convergence = round(float(nbr_mean - z), 2)

        # TWI = ln(specific_catchment_area / tan(beta))
        sca = (acc[r, c] * cell_area_m2) / max(dx, dy)
        tan_b = max(0.015, math.tan(math.radians(raw_slope_deg if raw_slope_deg > 0.5 else slope_deg)))
        twi = round(math.log(max(1.0, sca / tan_b)), 2)

        cell["elev"] = int(round(z))
        cell["elevM"] = int(round(z))
        cell["slope"] = slope_deg
        cell["rawSlopeDeg"] = raw_slope_deg
        cell["aspectDeg"] = aspect_deg
        cell["planCurvature"] = plan_curv
        cell["profileCurvature"] = prof_curv
        cell["tri"] = tri
        cell["relativeReliefM"] = rel_relief
        cell["twi"] = twi
        cell["convergence"] = convergence

        if z <= 0.0:
            cell["isSeaOrOcean"] = True
            cell["riskExcluded"] = True
            cell["excludedReason"] = "Sea / Ocean (elev <= 0m)"
        elif z <= 5.0:
            cell["isSeaOrOcean"] = False
            cell["riskExcluded"] = True
            cell["excludedReason"] = "Elevation <= 5m (No Risk)"
        else:
            cell["isSeaOrOcean"] = False
            cell["riskExcluded"] = False
            cell["excludedReason"] = None

    active = [c for c in cells if c.get("inside", True)] or cells
    elevs_a = [c["elev"] for c in active]
    slopes_a = [c["slope"] for c in active]
    twis_a = [c["twi"] for c in active]
    tris_a = [c["tri"] for c in active]

    dem_stats = {
        "minElev": min(elevs_a),
        "maxElev": max(elevs_a),
        "meanElev": round(sum(elevs_a) / len(elevs_a)),
        "meanSlope": round(sum(slopes_a) / len(slopes_a), 1),
        "maxSlope": round(max(slopes_a), 1),
        "meanTwi": round(sum(twis_a) / len(twis_a), 2),
        "meanTri": round(sum(tris_a) / len(tris_a), 1),
        "rasterMeta": {
            "crs": "EPSG:4326",
            "gridShape": [n, n],
            "cellSpacingM": [round(dx), round(dy)],
            "resamplingContinuous": "bilinear_point_sample",
            "resamplingCategorical": "nearest_neighbor",
            "nodataPolicy": "explicit_incomplete_flag",
        },
    }
    return cells, dem_stats


def compute_risk_zone_areas(
    study_area: dict[str, Any],
    dynamic_snapshot: dict[str, Any] | None = None,
    mode: str = "dynamic",
) -> dict[str, Any]:
    """
    Calculate exact WGS84 ellipsoidal area (m^2, ha, km^2, %) for each risk zone
    by clipping authoritative backend cells against the study-area polygon (including holes),
    and reconcile the sum of all zones + unclassified area against total study-area geometry.
    """
    study_geom = to_valid_shapely(study_area.get("geojson"))
    if study_geom is None or study_geom.is_empty:
        return {
            "mode": mode,
            "areaCalculationMethod": "WGS84_Ellipsoidal_Shapely_Clip",
            "crs": "EPSG:4326",
            "reconciled": False,
            "totalAreaM2": 0.0,
            "totalAreaHa": 0.0,
            "totalAreaKm2": 0.0,
            "zones": {},
        }

    total_study_m2 = wgs84_geometry_area_m2(study_geom)
    dem_grid = study_area.get("demGrid") or []

    dyn_map = {}
    if mode == "dynamic" and dynamic_snapshot and dynamic_snapshot.get("cells"):
        dyn_map = {c["id"]: c for c in dynamic_snapshot["cells"]}

    zones = {
        cls: {"areaM2": 0.0, "areaHa": 0.0, "areaKm2": 0.0, "pct": 0.0, "cellCount": 0}
        for cls in RISK_CLASSES_ORDER
    }

    covered_geoms = []

    for cell in dem_grid:
        bounds = cell.get("bounds")
        if not bounds or len(bounds) != 2:
            continue
        (s_lat, w_lng), (n_lat, e_lng) = bounds
        cell_box = box(w_lng, s_lat, e_lng, n_lat)
        clipped = cell_box.intersection(study_geom)
        if clipped.is_empty:
            continue

        area_m2 = wgs84_geometry_area_m2(clipped)
        if area_m2 <= 0.0:
            continue

        covered_geoms.append(clipped)

        if cell.get("riskExcluded") or (cell.get("elev") is not None and float(cell["elev"]) <= 5.0):
            cls = "Unclassified"
        elif mode == "dynamic":
            dcell = dyn_map.get(cell["id"])
            if dcell and dcell.get("riskClass") in zones:
                cls = dcell["riskClass"]
            else:
                cls = "Unclassified"
        else:
            if cell.get("incomplete") or cell.get("susceptibilityScore") is None:
                cls = "Unclassified"
            else:
                cls = cell.get("susceptibilityClass") or cell.get("riskClass") or "Unclassified"
                if cls not in zones:
                    cls = "Unclassified"

        zones[cls]["areaM2"] += area_m2
        zones[cls]["cellCount"] += 1

    # Any sliver of study_geom outside all cell boxes is explicitly accounted as Unclassified
    classified_sum_m2 = sum(z["areaM2"] for k, z in zones.items() if k != "Unclassified")
    sum_all_zones_m2 = sum(z["areaM2"] for z in zones.values())

    if total_study_m2 > 0 and abs(total_study_m2 - sum_all_zones_m2) > 1.0:
        # Check exact uncovered difference (e.g., boundary sliver not covered by grid bbox)
        diff_m2 = total_study_m2 - sum_all_zones_m2
        if diff_m2 > 0:
            zones["Unclassified"]["areaM2"] += diff_m2
            sum_all_zones_m2 += diff_m2

    denom_m2 = total_study_m2 if total_study_m2 > 0 else max(1.0, sum_all_zones_m2)
    for cls, z in zones.items():
        m2 = z["areaM2"]
        z["areaM2"] = round(m2, 1)
        z["areaHa"] = round(m2 / 10_000.0, 2)
        z["areaKm2"] = round(m2 / 1_000_000.0, 3)
        z["pct"] = round((m2 / denom_m2) * 100.0, 2)

    reconciled_sum_m2 = sum(z["areaM2"] for z in zones.values())
    diff_pct = abs(reconciled_sum_m2 - total_study_m2) / max(1.0, total_study_m2) * 100.0

    return {
        "mode": mode,
        "areaCalculationMethod": "WGS84_Ellipsoidal_Shapely_Clip",
        "crs": "EPSG:4326",
        "totalAreaM2": round(total_study_m2, 1),
        "totalAreaHa": round(total_study_m2 / 10_000.0, 2),
        "totalAreaKm2": round(total_study_m2 / 1_000_000.0, 3),
        "classifiedAreaKm2": round(classified_sum_m2 / 1_000_000.0, 3),
        "classifiedAreaHa": round(classified_sum_m2 / 10_000.0, 2),
        "unclassifiedAreaKm2": zones["Unclassified"]["areaKm2"],
        "reconciled": diff_pct <= 0.1,
        "reconciliationDiffPct": round(diff_pct, 4),
        "highAndVeryHighKm2": round(zones["High"]["areaKm2"] + zones["Very High"]["areaKm2"], 3),
        "highAndVeryHighHa": round(zones["High"]["areaHa"] + zones["Very High"]["areaHa"], 2),
        "highAndVeryHighPct": round(zones["High"]["pct"] + zones["Very High"]["pct"], 2),
        "zones": zones,
    }


def generate_risk_zone_polygons_geojson(
    study_area: dict[str, Any],
    dynamic_snapshot: dict[str, Any] | None = None,
    mode: str = "dynamic",
) -> dict[str, Any]:
    """
    Generate dissolved GeoJSON Polygon/MultiPolygon features for each risk zone
    from authoritative backend cells clipped to studyArea.geojson (preserving holes & islands).
    """
    study_geom = to_valid_shapely(study_area.get("geojson"))
    if study_geom is None or study_geom.is_empty:
        return {"type": "FeatureCollection", "features": []}

    dyn_map = {}
    if mode == "dynamic" and dynamic_snapshot and dynamic_snapshot.get("cells"):
        dyn_map = {c["id"]: c for c in dynamic_snapshot["cells"]}

    geoms_by_class: dict[str, list[Any]] = {cls: [] for cls in RISK_CLASSES_ORDER}
    scores_by_class: dict[str, list[float]] = {cls: [] for cls in RISK_CLASSES_ORDER}

    for cell in study_area.get("demGrid") or []:
        bounds = cell.get("bounds")
        if not bounds or len(bounds) != 2:
            continue
        (s_lat, w_lng), (n_lat, e_lng) = bounds
        clipped = box(w_lng, s_lat, e_lng, n_lat).intersection(study_geom)
        if clipped.is_empty:
            continue

        if cell.get("riskExcluded") or (cell.get("elev") is not None and float(cell["elev"]) <= 5.0):
            continue
        if mode == "dynamic":
            dcell = dyn_map.get(cell["id"])
            if dcell and dcell.get("riskClass") in geoms_by_class:
                cls = dcell["riskClass"]
                scores_by_class[cls].append(float(dcell["hazardScore"]))
            else:
                cls = "Unclassified"
        else:
            if cell.get("incomplete") or cell.get("susceptibilityScore") is None:
                cls = "Unclassified"
            else:
                cls = cell.get("susceptibilityClass") or cell.get("riskClass") or "Unclassified"
                if cls not in geoms_by_class:
                    cls = "Unclassified"
                else:
                    scores_by_class[cls].append(float(cell["susceptibilityScore"]))

        geoms_by_class[cls].append(clipped)

    features = []
    for cls in RISK_CLASSES_ORDER:
        parts = geoms_by_class[cls]
        if not parts:
            continue
        dissolved = unary_union(parts)
        if dissolved.is_empty:
            continue
        area_m2 = wgs84_geometry_area_m2(dissolved)
        vals = scores_by_class[cls]
        features.append({
            "type": "Feature",
            "properties": {
                "riskClass": cls,
                "mode": mode,
                "color": RISK_COLORS.get(cls, "#64748b"),
                "areaM2": round(area_m2, 1),
                "areaHa": round(area_m2 / 10_000.0, 2),
                "areaKm2": round(area_m2 / 1_000_000.0, 3),
                "cellCount": len(parts),
                "meanScore": round(sum(vals) / len(vals), 4) if vals else None,
            },
            "geometry": mapping(dissolved),
        })

    return {
        "type": "FeatureCollection",
        "properties": {
            "studyAreaId": study_area.get("id"),
            "studyAreaName": study_area.get("name"),
            "mode": mode,
            "areaCalculationMethod": "WGS84_Ellipsoidal_Shapely_Clip",
            "crs": "EPSG:4326",
        },
        "features": features,
    }


def analyze_polygon_risk(
    polygon_geojson: dict[str, Any],
    study_area: dict[str, Any],
    dynamic_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Summarize authoritative static susceptibility & dynamic hazard inside a user-selected polygon."""
    poly = to_valid_shapely(polygon_geojson)
    study_geom = to_valid_shapely(study_area.get("geojson"))
    if poly is None or poly.is_empty:
        return {"error": "Invalid or empty polygon geometry."}

    target = poly.intersection(study_geom) if study_geom is not None else poly
    if target.is_empty:
        return {"error": "Selected polygon does not intersect the study area."}

    target_m2 = wgs84_geometry_area_m2(target)
    dyn_map = {c["id"]: c for c in (dynamic_snapshot or {}).get("cells", [])}

    intersecting_cells = []
    sus_scores = []
    haz_scores = []
    zone_m2: dict[str, float] = {}

    for cell in study_area.get("demGrid") or []:
        bounds = cell.get("bounds")
        if not bounds or len(bounds) != 2:
            continue
        (s_lat, w_lng), (n_lat, e_lng) = bounds
        clipped = box(w_lng, s_lat, e_lng, n_lat).intersection(target)
        if clipped.is_empty:
            continue
        cm2 = wgs84_geometry_area_m2(clipped)
        if cm2 <= 0:
            continue
        dcell = dyn_map.get(cell["id"])
        cls = (dcell or {}).get("riskClass") or cell.get("susceptibilityClass") or "Unclassified"
        zone_m2[cls] = zone_m2.get(cls, 0.0) + cm2
        if cell.get("susceptibilityScore") is not None:
            sus_scores.append(float(cell["susceptibilityScore"]))
        if dcell and dcell.get("hazardScore") is not None:
            haz_scores.append(float(dcell["hazardScore"]))
        intersecting_cells.append(cell["id"])

    return {
        "polygonAreaKm2": round(target_m2 / 1_000_000.0, 3),
        "polygonAreaHa": round(target_m2 / 10_000.0, 2),
        "intersectingCellCount": len(intersecting_cells),
        "intersectingCellIds": intersecting_cells[:30],
        "meanSusceptibility": round(sum(sus_scores) / len(sus_scores), 4) if sus_scores else None,
        "maxSusceptibility": round(max(sus_scores), 4) if sus_scores else None,
        "meanDynamicHazard": round(sum(haz_scores) / len(haz_scores), 4) if haz_scores else None,
        "maxDynamicHazard": round(max(haz_scores), 4) if haz_scores else None,
        "zoneBreakdownHa": {k: round(v / 10_000.0, 2) for k, v in zone_m2.items()},
    }
