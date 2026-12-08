"""Exposure & consequence modeling: Shapely intersection of risk zones with OSM/GeoJSON roads, settlements, and critical facilities."""

import json
import math
import urllib.parse
import urllib.request
from typing import Any

from shapely.geometry import LineString, MultiLineString, Point, shape
from shapely.validation import make_valid

from .raster_gis import RISK_CLASSES_ORDER, _wgs84_meters_per_degree, generate_risk_zone_polygons_geojson

OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
)


def _line_length_km_wgs84(geom) -> float:
    """Compute exact WGS84 metric length (km) of a Shapely LineString or MultiLineString."""
    if geom is None or geom.is_empty:
        return 0.0
    if geom.geom_type == "LineString":
        coords = list(geom.coords)
        if len(coords) < 2:
            return 0.0
        total_m = 0.0
        for i in range(1, len(coords)):
            lng0, lat0 = float(coords[i - 1][0]), float(coords[i - 1][1])
            lng1, lat1 = float(coords[i][0]), float(coords[i][1])
            kx, ky = _wgs84_meters_per_degree((lat0 + lat1) / 2.0)
            dx = (lng1 - lng0) * kx
            dy = (lat1 - lat0) * ky
            total_m += math.hypot(dx, dy)
        return total_m / 1000.0
    if geom.geom_type in ("MultiLineString", "GeometryCollection"):
        return sum(_line_length_km_wgs84(g) for g in geom.geoms)
    return 0.0


def fetch_osm_exposure(bbox: dict[str, float], timeout_sec: float = 6.0) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Attempt to fetch real roads, settlements, and critical facilities from OpenStreetMap Overpass API.
    Never fabricates data: returns ([], {"available": False, ...}) if Overpass is unreachable.
    """
    min_lat = float(bbox["minLat"])
    max_lat = float(bbox["maxLat"])
    min_lng = float(bbox["minLng"])
    max_lng = float(bbox["maxLng"])

    # Guard against huge national-scale Overpass queries
    if (max_lat - min_lat) > 3.0 or (max_lng - min_lng) > 3.0:
        return [], {
            "available": False,
            "provider": "OpenStreetMap Overpass API",
            "reason": "Study area bbox exceeds 3 deg regional Overpass limit; upload regional GeoJSON instead.",
        }

    query = (
        f'[out:json][timeout:8];('
        f'node["place"~"city|town|village|hamlet"]({min_lat},{min_lng},{max_lat},{max_lng});'
        f'way["highway"~"motorway|trunk|primary|secondary|tertiary|unclassified|residential|road"]({min_lat},{min_lng},{max_lat},{max_lng});'
        f'node["amenity"~"hospital|clinic|school"]({min_lat},{min_lng},{max_lat},{max_lng});'
        f');out geom qt 600;'
    )
    payload = urllib.parse.urlencode({"data": query}).encode("utf-8")

    last_err = None
    for ep in OVERPASS_ENDPOINTS:
        try:
            req = urllib.request.Request(
                ep,
                data=payload,
                headers={"User-Agent": "GeoRisk-Landslide-Intelligence/1.0"},
            )
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            elements = data.get("elements") or []
            features = []
            for el in elements:
                tags = el.get("tags") or {}
                name = str(tags.get("name") or "").strip()
                if el.get("type") == "node" and "lat" in el and "lon" in el:
                    if "place" in tags:
                        category = "settlement"
                        subtype = tags["place"]
                    elif "amenity" in tags:
                        category = "facility"
                        subtype = tags["amenity"]
                    else:
                        continue
                    features.append({
                        "category": category,
                        "subtype": subtype,
                        "name": name or f"{subtype.title()} ({el['id']})",
                        "geometry": {"type": "Point", "coordinates": [float(el["lon"]), float(el["lat"])]},
                    })
                elif el.get("type") == "way" and "highway" in tags and el.get("geometry"):
                    coords = [[float(pt["lon"]), float(pt["lat"])] for pt in el["geometry"] if "lat" in pt and "lon" in pt]
                    if len(coords) >= 2:
                        features.append({
                            "category": "road",
                            "subtype": tags["highway"],
                            "name": name or f"{tags['highway'].title()} Road",
                            "geometry": {"type": "LineString", "coordinates": coords},
                        })
            return features, {
                "available": True,
                "provider": "OpenStreetMap Overpass API",
                "endpoint": ep,
                "featureCount": len(features),
            }
        except Exception as exc:
            last_err = str(exc)
            continue

    return [], {
        "available": False,
        "provider": "OpenStreetMap Overpass API",
        "reason": f"Overpass API unreachable ({last_err or 'unknown error'})",
    }


def parse_uploaded_exposure_geojson(geojson_obj: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Parse a user-uploaded GeoJSON FeatureCollection into normalized exposure features
    (categories: 'road', 'settlement', 'facility').
    """
    if not isinstance(geojson_obj, dict) or geojson_obj.get("type") != "FeatureCollection":
        raise ValueError("Exposure upload must be a GeoJSON FeatureCollection.")

    raw_feats = geojson_obj.get("features") or []
    if not raw_feats:
        raise ValueError("Uploaded GeoJSON FeatureCollection contains no features.")

    normalized = []
    for idx, feat in enumerate(raw_feats[:2000]):
        geom = (feat or {}).get("geometry")
        props = (feat or {}).get("properties") or {}
        if not geom or not isinstance(geom, dict):
            continue
        gtype = geom.get("type")
        raw_cat = str(props.get("category") or "").lower().strip()
        if raw_cat in ("road", "settlement", "facility"):
            category = raw_cat
        elif gtype in ("LineString", "MultiLineString") or props.get("highway"):
            category = "road"
        elif props.get("amenity") or props.get("facility") or props.get("bridge"):
            category = "facility"
        else:
            category = "settlement"

        subtype = str(
            props.get("subtype")
            or props.get("highway")
            or props.get("place")
            or props.get("amenity")
            or category
        )
        name = str(props.get("name") or f"{subtype.title()} #{idx + 1}").strip()
        normalized.append({
            "category": category,
            "subtype": subtype,
            "name": name,
            "geometry": geom,
        })

    if not normalized:
        raise ValueError("No valid Point or LineString geometries found in uploaded GeoJSON.")
    return normalized


def compute_exposure_summary(
    study_area: dict[str, Any],
    features: list[dict[str, Any]],
    *,
    source_label: str = "Unavailable",
    dynamic_snapshot: dict[str, Any] | None = None,
    mode: str = "dynamic",
) -> dict[str, Any]:
    """
    Intersect authoritative backend risk-zone polygons with exposure features (roads,
    settlements, critical facilities) using Shapely and WGS84 geodesic lengths.
    """
    if not features:
        return {
            "available": False,
            "source": source_label,
            "mode": mode,
            "statusMessage": "Exposure data unavailable — Overpass API unreachable and no local exposure GeoJSON uploaded.",
            "totalRoadCount": 0,
            "highAndVeryHighRoadCount": 0,
            "atRiskRoadCount": 0,
            "totalRoadKm": 0.0,
            "highAndVeryHighRoadKm": 0.0,
            "totalSettlements": 0,
            "highAndVeryHighSettlements": 0,
            "totalFacilities": 0,
            "highAndVeryHighFacilities": 0,
            "exposedRoads": [],
            "exposedSettlementNames": [],
            "exposedFacilityNames": [],
            "byRiskZone": {},
        }

    zones_fc = generate_risk_zone_polygons_geojson(study_area, dynamic_snapshot, mode=mode)
    zone_geoms: dict[str, Any] = {}
    for feat in zones_fc.get("features") or []:
        cls = (feat.get("properties") or {}).get("riskClass")
        if cls in RISK_CLASSES_ORDER:
            g = shape(feat["geometry"])
            if not g.is_valid:
                g = make_valid(g)
            zone_geoms[cls] = g

    by_zone = {
        cls: {"roadKm": 0.0, "roadCount": 0, "settlementCount": 0, "facilityCount": 0}
        for cls in RISK_CLASSES_ORDER
        if cls != "Unclassified"
    }

    total_road_km = 0.0
    total_road_count = 0
    high_road_count = 0
    at_risk_road_count = 0
    total_settlements = 0
    total_facilities = 0
    exposed_roads = []
    road_geometries_for_map: list[dict[str, Any]] = []
    high_settlement_names: list[str] = []
    high_facility_names: list[str] = []
    risk_rank = {"Very High": 4, "High": 3, "Moderate": 2, "Low": 1, "Very Low": 0}

    for item in features:
        cat = item.get("category")
        name = str(item.get("name") or "Unnamed")
        subtype = str(item.get("subtype") or cat or "")
        try:
            g = shape(item["geometry"])
            if not g.is_valid:
                g = make_valid(g)
        except Exception:
            continue
        if g.is_empty:
            continue

        if cat == "road" and isinstance(g, (LineString, MultiLineString)):
            total_road_count += 1
            total_road_km += _line_length_km_wgs84(g)
            best_cls = None
            best_rank = -1
            exposed_high_km = 0.0
            exposed_mod_km = 0.0

            for cls, zgeom in zone_geoms.items():
                if cls not in by_zone:
                    continue
                inter = g.intersection(zgeom)
                if not inter.is_empty:
                    km = _line_length_km_wgs84(inter)
                    if km > 0.0:
                        by_zone[cls]["roadKm"] += km
                        by_zone[cls]["roadCount"] += 1
                        if cls in ("High", "Very High"):
                            exposed_high_km += km
                        elif cls == "Moderate":
                            exposed_mod_km += km
                        if risk_rank.get(cls, -1) > best_rank:
                            best_rank = risk_rank.get(cls, -1)
                            best_cls = cls

            if best_cls in ("High", "Very High"):
                high_road_count += 1
            if best_cls in ("Moderate", "High", "Very High"):
                at_risk_road_count += 1
                exposed_roads.append({
                    "name": name,
                    "subtype": subtype,
                    "riskClass": best_cls,
                    "exposedKm": round(exposed_high_km if exposed_high_km > 0 else exposed_mod_km, 2),
                })
            if len(road_geometries_for_map) < 200 and g.geom_type == "LineString":
                road_geometries_for_map.append({
                    "name": name,
                    "subtype": subtype,
                    "riskClass": best_cls or "Very Low",
                    "coordinates": [[round(float(x), 5), round(float(y), 5)] for x, y in list(g.coords)[:60]],
                })
        elif cat in ("settlement", "facility"):
            if cat == "settlement":
                total_settlements += 1
            else:
                total_facilities += 1

            pt = g if isinstance(g, Point) else g.representative_point()
            for cls, zgeom in zone_geoms.items():
                if cls not in by_zone:
                    continue
                if zgeom.covers(pt) or zgeom.intersects(g):
                    if cat == "settlement":
                        by_zone[cls]["settlementCount"] += 1
                        if cls in ("High", "Very High") and len(high_settlement_names) < 15:
                            high_settlement_names.append(f"{name} ({cls})")
                    else:
                        by_zone[cls]["facilityCount"] += 1
                        if cls in ("High", "Very High") and len(high_facility_names) < 15:
                            high_facility_names.append(f"{name} ({cls})")
                    break

    for cls in by_zone:
        by_zone[cls]["roadKm"] = round(by_zone[cls]["roadKm"], 2)

    high_road_km = round(by_zone["High"]["roadKm"] + by_zone["Very High"]["roadKm"], 2)
    high_settlements = by_zone["High"]["settlementCount"] + by_zone["Very High"]["settlementCount"]
    high_facilities = by_zone["High"]["facilityCount"] + by_zone["Very High"]["facilityCount"]

    exposed_roads.sort(key=lambda r: (risk_rank.get(r["riskClass"], 0), r["exposedKm"]), reverse=True)

    return {
        "available": True,
        "source": source_label,
        "mode": mode,
        "statusMessage": f"Intersected {len(features)} real infrastructure features ({total_road_count} roads) against {mode} risk-zone polygons.",
        "totalRoadCount": total_road_count,
        "highAndVeryHighRoadCount": high_road_count,
        "atRiskRoadCount": at_risk_road_count,
        "totalRoadKm": round(total_road_km, 2),
        "highAndVeryHighRoadKm": high_road_km,
        "totalSettlements": total_settlements,
        "highAndVeryHighSettlements": high_settlements,
        "totalFacilities": total_facilities,
        "highAndVeryHighFacilities": high_facilities,
        "exposedRoads": exposed_roads[:25],
        "roadFeatures": road_geometries_for_map,
        "exposedSettlementNames": high_settlement_names,
        "exposedFacilityNames": high_facility_names,
        "byRiskZone": by_zone,
    }


def simulate_landslide_runout(
    study_area: dict[str, Any],
    dynamic_snapshot: dict[str, Any] | None = None,
    *,
    scenario_cells: list[dict[str, Any]] | None = None,
    exposure_features: list[dict[str, Any]] | None = None,
    reach_angle_deg: float = 22.0,
) -> dict[str, Any]:
    """
    Trace illustrative D8 downslope topographic runout paths from high-hazard initiation cells
    and intersect the resulting corridor with roads, settlements, and critical facilities.
    Explicitly marked uncalibrated empirical reach-angle screening (not a geotechnical prediction).
    """
    from shapely.geometry import mapping
    from shapely.ops import unary_union

    dem_grid = study_area.get("demGrid") or []
    if not dem_grid:
        return {"available": False, "statusMessage": "No DEM grid available for runout simulation."}

    by_rc = {(c["row"], c["col"]): c for c in dem_grid}
    dyn_source = scenario_cells or (dynamic_snapshot or {}).get("cells") or []
    dyn_map = {c["id"]: c for c in dyn_source}

    candidates = []
    for c in dem_grid:
        if not c.get("inside", True) or c.get("riskExcluded") or (c.get("elev") is not None and float(c["elev"]) <= 5.0):
            continue
        dc = dyn_map.get(c["id"])
        h_score = float(dc["hazardScore"]) if (dc and dc.get("hazardScore") is not None) else float(c.get("susceptibilityScore") or 0.0)
        if h_score >= 0.25:
            candidates.append((h_score, c))

    candidates.sort(key=lambda item: item[0], reverse=True)
    # Focus on Moderate/High/Very High initiation cells (top 8 max)
    initiation = [item for item in candidates if item[0] >= 0.40][:8]
    if not initiation:
        initiation = candidates[:5]

    if not initiation:
        return {
            "available": True,
            "disclaimer": "Illustrative empirical reach-angle screening (uncalibrated) — not a site-specific geotechnical prediction.",
            "initiationCount": 0,
            "runoutPaths": [],
            "runoutFootprintGeoJson": {"type": "FeatureCollection", "features": []},
            "impactedRoadCount": 0,
            "impactedRoadKm": 0.0,
            "impactedRoads": [],
            "impactedSettlements": [],
            "impactedFacilities": [],
            "statusMessage": "No cells exceed the minimum hazard threshold (0.25) under current rainfall & soil moisture.",
        }

    runout_paths = []
    buffer_geoms = []
    tan_alpha = max(0.15, math.tan(math.radians(float(reach_angle_deg))))

    for h_score, start in initiation:
        path_cells = [start]
        visited = {(start["row"], start["col"])}
        curr = start
        start_elev = float(start.get("elev") or 0.0)

        for _ in range(12):
            r, col = curr["row"], curr["col"]
            curr_elev = float(curr.get("elev") or 0.0)
            best_nbr = None
            best_drop = 0.0
            for dr in (-1, 0, 1):
                for dc_i in (-1, 0, 1):
                    if dr == 0 and dc_i == 0:
                        continue
                    nbr = by_rc.get((r + dr, col + dc_i))
                    if not nbr or (nbr["row"], nbr["col"]) in visited:
                        continue
                    nbr_elev = float(nbr.get("elev") or 0.0)
                    drop = curr_elev - nbr_elev
                    if drop > best_drop:
                        best_drop = drop
                        best_nbr = nbr
            if not best_nbr:
                break
            path_cells.append(best_nbr)
            visited.add((best_nbr["row"], best_nbr["col"]))
            curr = best_nbr
            if float(curr.get("elev") or 0.0) <= 5.0:
                break
            # Stop if horizontal runout exceeds empirical reach length L = dZ / tan(alpha)
            kx, ky = _wgs84_meters_per_degree(start["lat"])
            dist_m = math.hypot((curr["lng"] - start["lng"]) * kx, (curr["lat"] - start["lat"]) * ky)
            drop_total = max(10.0, start_elev - float(curr.get("elev") or 0.0))
            if dist_m > (drop_total / tan_alpha) * 1.4:
                break

        coords = [[round(float(c["lng"]), 5), round(float(c["lat"]), 5)] for c in path_cells]
        if len(coords) == 1:
            # Extend slightly down-aspect if isolated peak cell
            ang = math.radians(float(start.get("aspectDeg") or 180.0))
            coords.append([round(coords[0][0] + 0.012 * math.sin(ang), 5), round(coords[0][1] + 0.012 * math.cos(ang), 5)])

        line = LineString(coords)
        length_km = round(_line_length_km_wgs84(line), 2)
        drop_m = round(max(0.0, start_elev - float(path_cells[-1].get("elev") or 0.0)))
        buffer_geoms.append(line.buffer(0.008))

        runout_paths.append({
            "sourceCellId": start["id"],
            "sourceHazard": round(h_score, 3),
            "sourceSlopeDeg": start.get("slope"),
            "startElevM": round(start_elev),
            "endElevM": round(float(path_cells[-1].get("elev") or 0.0)),
            "dropM": drop_m,
            "lengthKm": length_km,
            "coordinates": coords,
        })

    footprint = unary_union(buffer_geoms) if buffer_geoms else None
    footprint_fc = (
        {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"type": "runout_corridor"}, "geometry": mapping(footprint)}]}
        if footprint is not None and not footprint.is_empty
        else {"type": "FeatureCollection", "features": []}
    )

    impacted_roads = []
    impacted_road_km = 0.0
    impacted_settlements = []
    impacted_facilities = []

    if footprint is not None and not footprint.is_empty and exposure_features:
        for item in exposure_features:
            cat = item.get("category")
            name = str(item.get("name") or "Unnamed")
            try:
                g = shape(item["geometry"])
                if not g.is_valid:
                    g = make_valid(g)
            except Exception:
                continue
            if g.is_empty:
                continue
            if cat == "road" and isinstance(g, (LineString, MultiLineString)):
                inter = g.intersection(footprint)
                if not inter.is_empty:
                    km = round(_line_length_km_wgs84(inter), 2)
                    if km > 0:
                        impacted_road_km += km
                        impacted_roads.append({"name": name, "impactedKm": km})
            elif cat == "settlement" and footprint.intersects(g):
                impacted_settlements.append(name)
            elif cat == "facility" and footprint.intersects(g):
                impacted_facilities.append(name)

    return {
        "available": True,
        "disclaimer": "Illustrative empirical reach-angle screening (uncalibrated) — not a site-specific geotechnical prediction.",
        "reachAngleDeg": reach_angle_deg,
        "initiationCount": len(runout_paths),
        "runoutPaths": runout_paths,
        "runoutFootprintGeoJson": footprint_fc,
        "impactedRoadCount": len(impacted_roads),
        "impactedRoadKm": round(impacted_road_km, 2),
        "impactedRoads": impacted_roads[:15],
        "impactedSettlements": impacted_settlements[:15],
        "impactedFacilities": impacted_facilities[:15],
        "statusMessage": f"Simulated {len(runout_paths)} downslope landslide runout paths from highest-hazard slopes.",
    }
