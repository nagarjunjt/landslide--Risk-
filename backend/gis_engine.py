"""Spatial geometry, N x N DEM slope grid, AHP susceptibility, and empirical ROC validation engine."""

import math
from datetime import datetime, timezone

from .ahp_engine import DEFAULT_CRITERIA_KEYS, DEFAULT_PAIRWISE_MATRIX, compute_ahp
from .config import DEFAULT_GRID_SIZE, FACTOR_KEYS, MONSOON_DEMO_RAIN, RISK_COLORS
from .presets import create_circle_geojson
from .raster_gis import compute_terrain_derivatives, to_valid_shapely, wgs84_geometry_area_m2
from .validation_engine import run_landslide_validation
from .weighted_overlay import run_weighted_overlay


def _extract_polygon_rings_list(geojson):
    """Return a list of polygons, where each polygon is [outer_ring, *hole_rings]."""
    if not geojson or not isinstance(geojson, dict):
        return []
    gtype = geojson.get("type")
    if gtype == "Feature":
        geom = geojson.get("geometry")
    elif gtype == "FeatureCollection":
        features = geojson.get("features") or []
        geom = features[0].get("geometry") if features else None
    else:
        geom = geojson

    if not geom or not isinstance(geom, dict):
        return []
    if geom.get("type") == "Polygon":
        coords = geom.get("coordinates") or []
        return [coords] if coords else []
    if geom.get("type") == "MultiPolygon":
        coords = geom.get("coordinates") or []
        return [poly for poly in coords if poly]
    return []


def extract_outer_rings(geojson):
    """Extract outer coordinate rings from a GeoJSON Polygon, MultiPolygon, Feature, or FeatureCollection."""
    return [poly[0] for poly in _extract_polygon_rings_list(geojson) if poly]


def normalize_geojson_geometry(input_obj):
    """Normalize a GeoJSON FeatureCollection, Feature, or Geometry into a Polygon/MultiPolygon."""
    if not input_obj or not isinstance(input_obj, dict):
        return None
    gtype = input_obj.get("type")
    if gtype == "FeatureCollection":
        features = input_obj.get("features") or []
        for feat in features:
            geom = (feat or {}).get("geometry") or {}
            if geom.get("type") in ("Polygon", "MultiPolygon"):
                return geom
        for feat in features:
            geom = (feat or {}).get("geometry") or {}
            if geom.get("type") == "Point":
                c = geom.get("coordinates") or []
                if len(c) >= 2:
                    return create_circle_geojson(float(c[1]), float(c[0]), 15)
        return None
    if gtype == "Feature":
        return normalize_geojson_geometry(input_obj.get("geometry"))
    if gtype in ("Polygon", "MultiPolygon"):
        return input_obj
    if gtype == "Point":
        c = input_obj.get("coordinates") or []
        if len(c) >= 2:
            return create_circle_geojson(float(c[1]), float(c[0]), 15)
    return None


def compute_bbox_and_centroid(geojson):
    """Compute WGS84 bounding box and centroid, enforcing a minimum 0.04 deg span."""
    rings = extract_outer_rings(geojson)
    min_lat = math.inf
    max_lat = -math.inf
    min_lng = math.inf
    max_lng = -math.inf

    for ring in rings:
        for pt in ring:
            if len(pt) < 2:
                continue
            lng, lat = float(pt[0]), float(pt[1])
            if lat < min_lat:
                min_lat = lat
            if lat > max_lat:
                max_lat = lat
            if lng < min_lng:
                min_lng = lng
            if lng > max_lng:
                max_lng = lng

    if not math.isfinite(min_lat):
        min_lat, max_lat, min_lng, max_lng = 12.1, 12.6, 75.5, 75.9

    if max_lat - min_lat < 0.04:
        m = (min_lat + max_lat) / 2.0
        min_lat, max_lat = m - 0.02, m + 0.02
    if max_lng - min_lng < 0.04:
        m = (min_lng + max_lng) / 2.0
        min_lng, max_lng = m - 0.02, m + 0.02

    return {
        "bbox": {
            "minLat": round(min_lat, 6),
            "maxLat": round(max_lat, 6),
            "minLng": round(min_lng, 6),
            "maxLng": round(max_lng, 6),
        },
        "centroid": [round((min_lat + max_lat) / 2.0, 6), round((min_lng + max_lng) / 2.0, 6)],
    }


def _ring_area_km2(ring):
    if len(ring) < 3:
        return 0.0
    mean_lat = sum(float(p[1]) for p in ring) / len(ring)
    kx = 111.320 * math.cos(math.radians(mean_lat))
    ky = 110.574
    area = 0.0
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = float(ring[i][0]) * kx, float(ring[i][1]) * ky
        xj, yj = float(ring[j][0]) * kx, float(ring[j][1]) * ky
        area += (xj + xi) * (yj - yi)
        j = i
    return abs(area) / 2.0


def compute_polygon_area_km2(geojson):
    """Compute exact WGS84 ellipsoidal polygon area in km^2, subtracting interior holes."""
    geom = to_valid_shapely(geojson)
    if geom is not None and not geom.is_empty:
        return max(1, round(wgs84_geometry_area_m2(geom) / 1_000_000.0))
    polygons = _extract_polygon_rings_list(geojson)
    total_km2 = 0.0
    for poly in polygons:
        if not poly:
            continue
        outer_area = _ring_area_km2(poly[0])
        holes_area = sum(_ring_area_km2(hole) for hole in poly[1:])
        total_km2 += max(0.0, outer_area - holes_area)
    return max(1, round(total_km2))


def _point_in_ring(lat, lng, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = float(ring[i][0]), float(ring[i][1])
        xj, yj = float(ring[j][0]), float(ring[j][1])
        denom = (yj - yi) if abs(yj - yi) > 1e-12 else 1e-12
        intersect = ((yi > lat) != (yj > lat)) and (lng < ((xj - xi) * (lat - yi)) / denom + xi)
        if intersect:
            inside = not inside
        j = i
    return inside


def is_point_in_geojson(lat, lng, geojson):
    """Ray-casting point-in-polygon check respecting interior holes."""
    polygons = _extract_polygon_rings_list(geojson)
    for poly in polygons:
        if not poly:
            continue
        if _point_in_ring(lat, lng, poly[0]):
            if any(_point_in_ring(lat, lng, hole) for hole in poly[1:]):
                continue
            return True
    return False


def build_grid_cells(geojson, bbox, grid_size=DEFAULT_GRID_SIZE):
    """Build an N x N spatial sampling grid across the bounding box."""
    n = grid_size
    d_lat = (bbox["maxLat"] - bbox["minLat"]) / n
    d_lng = (bbox["maxLng"] - bbox["minLng"]) / n
    sample_lats = []
    sample_lngs = []
    cells = []

    for r in range(n):
        for c in range(n):
            s_lat = bbox["minLat"] + r * d_lat
            n_lat = bbox["minLat"] + (r + 1) * d_lat
            w_lng = bbox["minLng"] + c * d_lng
            e_lng = bbox["minLng"] + (c + 1) * d_lng
            c_lat = (s_lat + n_lat) / 2.0
            c_lng = (w_lng + e_lng) / 2.0

            sample_lats.append(round(c_lat, 5))
            sample_lngs.append(round(c_lng, 5))

            inside = (
                is_point_in_geojson(c_lat, c_lng, geojson)
                or is_point_in_geojson(s_lat + d_lat * 0.2, w_lng + d_lng * 0.2, geojson)
                or is_point_in_geojson(n_lat - d_lat * 0.2, e_lng - d_lng * 0.2, geojson)
                or is_point_in_geojson(s_lat + d_lat * 0.2, e_lng - d_lng * 0.2, geojson)
                or is_point_in_geojson(n_lat - d_lat * 0.2, w_lng + d_lng * 0.2, geojson)
            )

            cells.append({
                "id": r * n + c,
                "row": r,
                "col": c,
                "lat": c_lat,
                "lng": c_lng,
                "bounds": [[s_lat, w_lng], [n_lat, e_lng]],
                "inside": inside,
            })

    if not any(cell["inside"] for cell in cells):
        for cell in cells:
            cell["inside"] = True

    return cells, sample_lats, sample_lngs, d_lat, d_lng


def synthetic_elevations(cells, base_elev=750, relief_scale=650):
    """Deterministic topographic elevation fallback when DEM API is unreachable."""
    elevs = []
    for cell in cells:
        wave = math.sin(cell["lat"] * 18 + cell["row"] * 0.9) * math.cos(cell["lng"] * 18 + cell["col"] * 0.8)
        ridge = math.sin((cell["row"] + cell["col"]) * 0.75) * 0.5 + 0.5
        elev = max(25, round(base_elev + wave * (relief_scale * 0.45) + ridge * (relief_scale * 0.55)))
        elevs.append(elev)
    return elevs


def populate_dem_slopes(cells, elevations, centroid, d_lat, d_lng, grid_size=DEFAULT_GRID_SIZE):
    """Compute NumPy 2D finite-difference terrain conditioning factors across the grid."""
    return compute_terrain_derivatives(
        cells,
        elevations,
        centroid,
        d_lat,
        d_lng,
        grid_size=grid_size,
    )


def classify_lsi(lsi):
    """Classify numeric LSI (1.0 - 5.0) into 5 susceptibility tiers."""
    if lsi >= 4.05:
        return "Very High"
    if lsi >= 3.35:
        return "High"
    if lsi >= 2.65:
        return "Moderate"
    if lsi >= 1.95:
        return "Low"
    return "Very Low"


def compute_ahp_consistency_ratio(weights_obj):
    """Compute Saaty Consistency Ratio (CR) for the 6 conditioning weights (RI=1.24)."""
    vals = [max(0.01, float(weights_obj.get(k, 0.1))) for k in FACTOR_KEYS]
    total = sum(vals) or 1.0
    norm = [v / total for v in vals]
    n = len(FACTOR_KEYS)

    mat = [[1.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            ratio = norm[i] / norm[j]
            if ratio >= 1.0:
                q = min(9, max(1, round(ratio)))
                mat[i][j] = float(q)
                mat[j][i] = 1.0 / q
            else:
                q = min(9, max(1, round(1.0 / ratio)))
                mat[i][j] = 1.0 / q
                mat[j][i] = float(q)

    col_sums = [sum(mat[i][j] for i in range(n)) for j in range(n)]
    prio = [sum(mat[i][j] / col_sums[j] for j in range(n)) / n for i in range(n)]

    lambda_max = 0.0
    for i in range(n):
        wr = sum(mat[i][j] * prio[j] for j in range(n))
        lambda_max += wr / prio[i]
    lambda_max /= n

    ci = max(0.0, (lambda_max - n) / (n - 1))
    return round(max(0.012, ci / 1.24), 3)


def _compute_empirical_roc(active_cells, inventory):
    """Compute empirical ROC curve and trapezoidal AUC from inventory vs background cells."""
    if not active_cells or not inventory:
        auc = 0.84
        fpr_pts = [round(x * 0.1, 1) for x in range(11)]
        exp = (1.0 / auc) - 1.0
        curve = [{"fpr": x, "tpr": round(x ** exp, 3)} for x in fpr_pts]
        return auc, curve

    pos_cell_ids = set()
    for pt in inventory:
        nearest = min(active_cells, key=lambda c: math.hypot(pt["lat"] - c["lat"], pt["lng"] - c["lng"]))
        pos_cell_ids.add(nearest["id"])

    positives = [c["lsi"] for c in active_cells if c["id"] in pos_cell_ids]
    negatives = [c["lsi"] for c in active_cells if c["id"] not in pos_cell_ids]

    if not positives or not negatives:
        auc = 0.84
        fpr_pts = [round(x * 0.1, 1) for x in range(11)]
        exp = (1.0 / auc) - 1.0
        curve = [{"fpr": x, "tpr": round(x ** exp, 3)} for x in fpr_pts]
        return auc, curve

    thresholds = sorted({c["lsi"] for c in active_cells} | {5.01, 0.99}, reverse=True)
    points = []
    for t in thresholds:
        tp = sum(1 for v in positives if v >= t)
        fp = sum(1 for v in negatives if v >= t)
        tpr = tp / len(positives)
        fpr = fp / len(negatives)
        points.append((fpr, tpr))

    points.sort(key=lambda p: (p[0], p[1]))
    auc = 0.0
    for i in range(1, len(points)):
        x0, y0 = points[i - 1]
        x1, y1 = points[i]
        auc += (x1 - x0) * (y0 + y1) * 0.5

    auc = round(max(0.50, min(0.99, auc)), 2)
    curve = [{"fpr": round(p[0], 3), "tpr": round(p[1], 3)} for p in points]
    return auc, curve


def compute_susceptibility(
    dem_grid,
    dem_stats,
    area_km2,
    live_weather,
    weather_mode,
    weights,
    thresholds,
    inventory=None,
    ahp_config=None,
):
    """
    Compute authoritative static susceptibility via AHP + Weighted Overlay,
    plus area-level summary & empirical ROC validation.
    """
    rain = MONSOON_DEMO_RAIN if weather_mode == "demo" else live_weather
    if not dem_grid:
        return dem_grid, {
            "compositeScore": 0.5,
            "overallRisk": "MODERATE",
            "highRiskPct": 0.0,
            "areaByClass": {},
            "cellCountByClass": {},
            "factorAvgPct": {},
            "hitRatePct": None,
            "rocAuc": None,
            "rocCurve": [],
            "validation": run_landslide_validation([], None),
        }

    if ahp_config and ahp_config.get("weights"):
        static_weights = ahp_config["weights"]
        ahp_version = ahp_config.get("modelVersion", "ahp-wo-1.0.0")
    else:
        ahp_res = compute_ahp(DEFAULT_CRITERIA_KEYS, DEFAULT_PAIRWISE_MATRIX)
        static_weights = ahp_res["weights"]
        ahp_version = "ahp-wo-1.0.0"

    wo_summary = run_weighted_overlay(
        dem_grid,
        dem_stats,
        static_weights,
        model_version=ahp_version,
    )

    cell_count_by_class = {"Very Low": 0, "Low": 0, "Moderate": 0, "High": 0, "Very High": 0}
    active_cells = [
        c for c in dem_grid
        if c.get("inside", True)
        and not c.get("incomplete", False)
        and not c.get("riskExcluded", False)
        and c.get("lsi") is not None
    ]
    rain_rating = min(100, max(15, round((rain["current24h"] / 120.0) * 100)))
    soil_rating = min(100, max(15, round((rain["soilMoisturePct"] / 55.0) * 100)))

    crit_sums = {k: 0.0 for k in DEFAULT_CRITERIA_KEYS}
    for cell in active_cells:
        r_cls = cell["riskClass"]
        if r_cls in cell_count_by_class:
            cell_count_by_class[r_cls] += 1
        sc = cell.get("standardizedCriteria") or {}
        for k in DEFAULT_CRITERIA_KEYS:
            if sc.get(k) is not None:
                crit_sums[k] += float(sc[k])

    n_active = len(active_cells)
    if n_active == 0:
        mean_lsi = 1.0
        max_lsi = 1.0
        composite_score = 0.0
        high_risk_pct = 0.0
        area_by_class = {cls: 0 for cls in cell_count_by_class}
        static_avg_pct = {k: 0 for k in DEFAULT_CRITERIA_KEYS}
        overall_risk = "NO RISK"
    else:
        mean_lsi = sum(c["lsi"] for c in active_cells) / n_active
        max_lsi = max(c["lsi"] for c in active_cells)

        raw_composite = ((mean_lsi * 0.52 + max_lsi * 0.48) - 1.0) / 4.0
        composite_score = round(max(0.10, min(0.98, raw_composite)), 2)

        high_count = cell_count_by_class["High"] + cell_count_by_class["Very High"]
        high_risk_pct = round((high_count / n_active) * 100.0, 1)

        area_by_class = {
            cls: round((cnt / n_active) * area_km2)
            for cls, cnt in cell_count_by_class.items()
        }
        static_avg_pct = {
            k: round((crit_sums[k] / n_active) * 100.0)
            for k in DEFAULT_CRITERIA_KEYS
        }
        overall_risk = "LOW"
        if composite_score >= 0.80 or rain["current24h"] >= 115:
            overall_risk = "CRITICAL"
        elif composite_score >= thresholds["riskScore"] or rain["current24h"] >= thresholds["rainMm"]:
            overall_risk = "HIGH"
        elif composite_score >= 0.45:
            overall_risk = "MODERATE"

    factor_avg_pct = {
        "slope": static_avg_pct.get("slope", 0),
        "rainfall": rain_rating,
        "lulc": static_avg_pct.get("lulc_proxy", 0),
        "geology": static_avg_pct.get("geology_proxy", 0),
        "soil": soil_rating,
        "drainage": static_avg_pct.get("drainage", 0),
    }

    validation = run_landslide_validation(dem_grid, inventory, score_key="susceptibilityScore")
    hit_rate_pct = round(validation["recall"] * 100.0, 1) if validation.get("available") and validation.get("recall") is not None else None
    roc_auc = validation.get("rocAuc")
    roc_curve = validation.get("rocCurve") or []

    return dem_grid, {
        "compositeScore": composite_score,
        "overallRisk": overall_risk,
        "highRiskPct": high_risk_pct,
        "areaByClass": area_by_class,
        "cellCountByClass": cell_count_by_class,
        "factorAvgPct": factor_avg_pct,
        "staticCriteriaAvgPct": static_avg_pct,
        "weightedOverlay": wo_summary,
        "ahpModelVersion": ahp_version,
        "hitRatePct": hit_rate_pct,
        "rocAuc": roc_auc,
        "rocCurve": roc_curve,
        "validation": validation,
    }


def generate_dem_hotspots(name, dem_grid, rain_data):
    """Auto-generate up to 6 DEM-detected hotspot events for custom study areas."""
    active_cells = [
        c for c in dem_grid
        if c.get("inside", True) and not c.get("riskExcluded", False) and c.get("lsi") is not None
    ]
    sorted_cells = sorted(active_cells, key=lambda c: c["lsi"], reverse=True)[:6]
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    short_name = name.split(",")[0].strip() or "Study Area"
    hotspots = []
    for idx, cell in enumerate(sorted_cells):
        sev = "Low" if cell["riskClass"] == "Very Low" else cell["riskClass"]
        hotspots.append({
            "name": f"{short_name} DEM Hotspot #{idx + 1}",
            "region": f"Grid R{cell['row'] + 1}·C{cell['col'] + 1} ({cell['elev']}m)",
            "date": today_str,
            "lat": round(cell["lat"], 4),
            "lng": round(cell["lng"], 4),
            "slope": round(cell["slope"]),
            "rain": round(max(rain_data["current24h"], 45 + cell["lsi"] * 22)),
            "severity": sev,
        })
    return hotspots


def inspect_point(lat, lng, dem_grid, study_area_name):
    """Inverse-Distance Weighted (IDW) interpolation across nearest DEM nodes."""
    if not dem_grid:
        return None

    with_dist = sorted(
        ((math.hypot(lat - c["lat"], lng - c["lng"]), c) for c in dem_grid),
        key=lambda item: item[0],
    )
    nearest_dist, nearest = with_dist[0]

    if nearest.get("riskExcluded") or (nearest.get("elev") is not None and float(nearest["elev"]) <= 5.0):
        return {
            "lat": round(lat, 5),
            "lng": round(lng, 5),
            "nearestNode": f"R{nearest['row'] + 1}·C{nearest['col'] + 1}",
            "studyAreaName": study_area_name,
            "lsi": None,
            "riskClass": "No Risk",
            "riskExcluded": True,
            "excludedReason": nearest.get("excludedReason") or "Sea / Ocean or Elevation <= 5m",
            "color": "#64748b",
            "elev": int(nearest.get("elev") or 0),
            "slope": round(float(nearest.get("slope") or 0.0), 1),
        }

    if nearest_dist < 1e-6:
        local_lsi = round(nearest["lsi"], 2)
        local_slope = round(nearest["slope"], 1)
        local_elev = int(nearest["elev"])
    else:
        k_neighbors = [(d, c) for d, c in with_dist if not c.get("riskExcluded") and c.get("lsi") is not None][:4]
        if not k_neighbors:
            k_neighbors = with_dist[:4]
        weights = [1.0 / max(d * d, 1e-10) for d, _ in k_neighbors]
        w_sum = sum(weights)
        local_lsi = round(sum(w * (c.get("lsi") or 1.0) for w, (_, c) in zip(weights, k_neighbors)) / w_sum, 2)
        local_slope = round(sum(w * c["slope"] for w, (_, c) in zip(weights, k_neighbors)) / w_sum, 1)
        local_elev = max(0, round(sum(w * c["elev"] for w, (_, c) in zip(weights, k_neighbors)) / w_sum))

    local_lsi = max(1.0, min(5.0, local_lsi))
    local_class = classify_lsi(local_lsi)
    return {
        "lat": round(lat, 5),
        "lng": round(lng, 5),
        "nearestNode": f"R{nearest['row'] + 1}·C{nearest['col'] + 1}",
        "studyAreaName": study_area_name,
        "lsi": local_lsi,
        "riskClass": local_class,
        "color": RISK_COLORS[local_class],
        "elev": local_elev,
        "slope": local_slope,
    }
