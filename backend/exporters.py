"""Server-side GeoJSON, CSV, and JSON report exporters."""

import csv
import io
import json
import re
from datetime import datetime, timezone

from .config import MONSOON_DEMO_RAIN
from .gis_engine import compute_ahp_consistency_ratio


def slugify(value):
    s = re.sub(r"[^a-z0-9]+", "_", (value or "study_area").lower()).strip("_")
    return s or "study_area"


def build_geojson_export(study_area, computed):
    features = [
        {
            "type": "Feature",
            "properties": {
                "layer": "study_area_boundary",
                "name": study_area["name"],
                "source": study_area["source"],
                "area_km2": study_area["areaKm2"],
                "composite_risk_score": computed["compositeScore"],
                "overall_risk": computed["overallRisk"],
            },
            "geometry": study_area["geojson"],
        }
    ]
    for cell in study_area["demGrid"]:
        if not cell.get("inside", True):
            continue
        [[s, w], [n, e]] = cell["bounds"]
        features.append({
            "type": "Feature",
            "properties": {
                "layer": "susceptibility_grid",
                "cell_id": f"R{cell['row'] + 1}C{cell['col'] + 1}",
                "elevation_m": cell["elev"],
                "slope_deg": cell["slope"],
                "lsi_score": cell["lsi"],
                "risk_class": cell["riskClass"],
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]],
            },
        })
    return json.dumps({"type": "FeatureCollection", "features": features}, indent=2)


def build_inventory_csv(inventory):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Name", "SubRegion", "Date", "Latitude", "Longitude", "Slope_Deg", "Trigger_Rain_mm", "Severity"])
    for pt in inventory:
        writer.writerow([
            pt["id"], pt["name"], pt["region"], pt["date"],
            pt["lat"], pt["lng"], pt["slope"], pt["rain"], pt["severity"],
        ])
    return buf.getvalue()


def build_json_report(study_area, config, computed, inventory):
    rain = MONSOON_DEMO_RAIN if config["weatherMode"] == "demo" else study_area["liveWeather"]
    payload = {
        "application": "GeoRisk — Landslide Intelligence (Full-Stack)",
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "studyArea": {
            "id": study_area["id"],
            "name": study_area["name"],
            "source": study_area["source"],
            "centroid": study_area["centroid"],
            "bbox": study_area["bbox"],
            "areaKm2": study_area["areaKm2"],
            "demStats": study_area["demStats"],
        },
        "weatherMode": config["weatherMode"],
        "rainfall": rain,
        "ahpWeights": config["weights"],
        "ahpConsistencyRatio": compute_ahp_consistency_ratio(config["weights"]),
        "results": computed,
        "inventory": inventory,
    }
    return json.dumps(payload, indent=2)
