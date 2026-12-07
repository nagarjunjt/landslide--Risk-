"""External geospatial and telemetry API clients (Terrarium 30m DEM, Open-Meteo, Macrostrat Geology & OSM Nominatim)."""

import io
import json
import math
import urllib.parse
import urllib.request

from .presets import STUDY_AREA_PRESETS


def _fetch_json(url, timeout=8.0, headers=None):
    req_headers = {
        "Accept": "application/json",
        "User-Agent": "GeoRisk-Landslide-Intelligence/1.0 (Civil Engineering Web GIS)",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw)


def fetch_terrarium_dem(sample_lats, sample_lngs, zoom=10):
    """Sample real 30m/90m SRTM/ASTER elevation from AWS Open Data Terrarium PNG tiles."""
    if not sample_lats or len(sample_lats) != len(sample_lngs):
        return None, False
    try:
        from PIL import Image
    except ImportError:
        return None, False

    n_tiles = 1 << zoom
    tile_cache = {}
    elevations = []

    try:
        for lat, lng in zip(sample_lats, sample_lngs):
            lat_c = max(-85.05, min(85.05, float(lat)))
            lng_c = max(-180.0, min(180.0, float(lng)))
            x_float = ((lng_c + 180.0) / 360.0) * n_tiles
            lat_rad = math.radians(lat_c)
            y_float = ((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0) * n_tiles

            tx = max(0, min(n_tiles - 1, int(x_float)))
            ty = max(0, min(n_tiles - 1, int(y_float)))
            key = (zoom, tx, ty)
            if key not in tile_cache:
                url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{zoom}/{tx}/{ty}.png"
                req = urllib.request.Request(url, headers={"User-Agent": "GeoRisk-Landslide-Intelligence/1.0"})
                with urllib.request.urlopen(req, timeout=8.0) as resp:
                    img = Image.open(io.BytesIO(resp.read())).convert("RGB")
                tile_cache[key] = img

            img = tile_cache[key]
            px = max(0, min(img.width - 1, int((x_float - tx) * img.width)))
            py = max(0, min(img.height - 1, int((y_float - ty) * img.height)))
            r, g, b = img.getpixel((px, py))
            elev = (r * 256.0 + g + b / 256.0) - 32768.0
            elevations.append(round(elev) if math.isfinite(elev) and -500 < elev < 9000 else 0)

        if len(elevations) == len(sample_lats):
            return elevations, True
    except Exception:
        pass
    return None, False


def fetch_copernicus_dem(sample_lats, sample_lngs):
    """Fetch real DEM elevation: Terrarium 30m/90m tiles first, then batched Open-Meteo Copernicus 90m."""
    elevs, ok = fetch_terrarium_dem(sample_lats, sample_lngs, zoom=10)
    if ok:
        return elevs, True

    if not sample_lats or len(sample_lats) != len(sample_lngs):
        return None, False

    cleaned = []
    chunk_size = 90
    try:
        for i in range(0, len(sample_lats), chunk_size):
            sub_lats = sample_lats[i : i + chunk_size]
            sub_lngs = sample_lngs[i : i + chunk_size]
            lats_str = ",".join(str(x) for x in sub_lats)
            lngs_str = ",".join(str(x) for x in sub_lngs)
            url = f"https://api.open-meteo.com/v1/elevation?latitude={lats_str}&longitude={lngs_str}"
            data = _fetch_json(url, timeout=8.0)
            part = data.get("elevation")
            if not isinstance(part, list) or len(part) != len(sub_lats):
                return None, False
            cleaned.extend(
                round(v) if isinstance(v, (int, float)) and math.isfinite(v) else 0
                for v in part
            )
        return cleaned, True
    except Exception:
        pass
    return None, False


def _score_lithology_text(text: str) -> float:
    """Map real Macrostrat lithology/unit description to documented relative susceptibility [0.25, 0.88]."""
    t = (text or "").lower()
    if any(k in t for k in ("unconsolidated", "alluvi", "colluvi", "clay", "loess", "moraine", "talus")):
        return 0.85
    if any(k in t for k in ("shale", "phyllite", "schist", "slate", "mudstone", "siltstone", "marl", "laterite")):
        return 0.72
    if any(k in t for k in ("sandstone", "limestone", "dolomite", "conglomerate", "basalt", "volcanic", "tuff")):
        return 0.54
    if any(k in t for k in ("granite", "gneiss", "quartzite", "crystalline", "metamorphic", "gabbro", "charnockite")):
        return 0.34
    return 0.50


def fetch_macrostrat_geology(cells):
    """
    Query Macrostrat v2 geological map API (CC-BY 4.0) on a spatially uniform 4x4 (up to 16-point)
    lattice across inside cells and assign nearest-mapped geological unit & lithology score.
    Returns (cells_updated_count, metadata_dict).
    """
    inside = [c for c in (cells or []) if c.get("inside", True)]
    if not inside:
        return 0, {"available": False, "provider": "Macrostrat v2"}

    # Build a spatially uniform up-to-4x4 lattice over bounding box of inside cells
    lats = sorted(c["lat"] for c in inside)
    lngs = sorted(c["lng"] for c in inside)
    min_lat, max_lat = lats[0], lats[-1]
    min_lng, max_lng = lngs[0], lngs[-1]
    anchors = []
    seen_ids = set()
    for i in range(4):
        t_lat = min_lat + (max_lat - min_lat) * (i + 0.5) / 4.0
        for j in range(4):
            t_lng = min_lng + (max_lng - min_lng) * (j + 0.5) / 4.0
            nearest = min(inside, key=lambda c: (c["lat"] - t_lat) ** 2 + (c["lng"] - t_lng) ** 2)
            if nearest["id"] not in seen_ids:
                seen_ids.add(nearest["id"])
                anchors.append(nearest)

    mapped_anchors = []
    for ac in anchors:
        url = f"https://macrostrat.org/api/v2/geologic_units/map?lat={ac['lat']:.4f}&lng={ac['lng']:.4f}"
        try:
            data = _fetch_json(url, timeout=4.0)
            units = (data.get("success") or {}).get("data") or []
            if isinstance(units, list) and units:
                u = units[0]
                unit_name = str(u.get("name") or u.get("strat_name") or "").strip()
                lith = str(u.get("lith") or u.get("descrip") or "").strip()
                if not unit_name and not lith:
                    continue
                unit_name = unit_name or "Mapped Unit"
                score = _score_lithology_text(f"{unit_name} {lith}")
                mapped_anchors.append({
                    "lat": ac["lat"],
                    "lng": ac["lng"],
                    "unit": unit_name,
                    "lith": lith,
                    "score": score,
                    "sourceId": u.get("source_id"),
                })
        except Exception:
            continue

    if not mapped_anchors:
        return 0, {"available": False, "provider": "Macrostrat v2"}

    updated = 0
    for c in cells:
        nearest = min(mapped_anchors, key=lambda a: (a["lat"] - c["lat"]) ** 2 + (a["lng"] - c["lng"]) ** 2)
        c["geologyScore"] = nearest["score"]
        c["geologyUnit"] = nearest["unit"]
        c["geologyLith"] = nearest["lith"]
        c["geologySource"] = "Macrostrat v2 (CC-BY 4.0)"
        c["geologyAssignmentMethod"] = "nearest_16pt_macrostrat_anchor"
        updated += 1

    return updated, {
        "available": True,
        "provider": "Macrostrat v2 (University of Wisconsin-Madison)",
        "license": "CC-BY 4.0",
        "anchorsQueried": len(anchors),
        "anchorsMapped": len(mapped_anchors),
        "assignmentMethod": "nearest_16pt_macrostrat_anchor",
        "sampleUnit": mapped_anchors[0]["unit"],
    }


def fetch_live_weather(lat, lng):
    """Fetch real-time rainfall, temperature, and 0-7cm soil moisture from Open-Meteo."""
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat:.4f}&longitude={lng:.4f}"
        f"&current=precipitation,rain,temperature_2m"
        f"&hourly=precipitation,soil_moisture_0_to_7cm"
        f"&daily=precipitation_sum&past_days=3&forecast_days=4&timezone=auto"
    )
    try:
        d = _fetch_json(url, timeout=8.0)
        daily = d.get("daily") or {}
        daily_times = daily.get("time") or []
        daily_sums = [round(float(v or 0.0), 1) for v in (daily.get("precipitation_sum") or [])]

        hourly = d.get("hourly") or {}
        hourly_rain = hourly.get("precipitation") or []
        hourly_soil = hourly.get("soil_moisture_0_to_7cm") or []

        today_idx = min(3, max(0, len(daily_sums) - 1))
        today_rain = daily_sums[today_idx] if daily_sums else 0.0
        hr_end = min(len(hourly_rain), (today_idx + 1) * 24)
        hr_start = max(0, hr_end - 24)
        sum_24h = round(sum(float(v or 0.0) for v in hourly_rain[hr_start:hr_end]), 1)

        valid_soils = [
            float(v) for v in hourly_soil[hr_start:hr_end]
            if isinstance(v, (int, float)) and math.isfinite(v)
        ]
        latest_soil = valid_soils[-1] if valid_soils else 0.32
        temp_c = float((d.get("current") or {}).get("temperature_2m") or 22.0)

        return {
            "current24h": round(max(today_rain, sum_24h), 1),
            "soilMoisturePct": round(latest_soil * 100.0, 1),
            "tempC": round(temp_c, 1),
            "dailyLabels": [t[5:] for t in daily_times],
            "dailyValues": daily_sums,
        }, True
    except Exception:
        return {
            "current24h": 16.4,
            "soilMoisturePct": 33.5,
            "tempC": 22.8,
            "dailyLabels": ["D-3", "D-2", "D-1", "Today", "D+1", "D+2", "D+3"],
            "dailyValues": [6.2, 11.4, 14.8, 16.4, 19.0, 12.5, 8.0],
        }, False


def geocode_nominatim(query):
    """Search OpenStreetMap Nominatim for a study area, with preset fallback if offline."""
    q = (query or "").strip()
    if not q:
        return {"results": [], "live": True, "fallbackPresets": []}

    encoded = urllib.parse.quote(q)
    url = (
        f"https://nominatim.openstreetmap.org/search"
        f"?q={encoded}&format=jsonv2&polygon_geojson=1&polygon_threshold=0.005&limit=5"
    )
    try:
        results = _fetch_json(url, timeout=8.0)
        return {"results": results if isinstance(results, list) else [], "live": True, "fallbackPresets": []}
    except Exception:
        q_low = q.lower()
        matches = [
            {
                "id": p["id"],
                "name": p["name"],
                "region": p["region"],
            }
            for p in STUDY_AREA_PRESETS
            if q_low in p["name"].lower() or q_low in p["region"].lower()
        ]
        return {"results": [], "live": False, "fallbackPresets": matches}
