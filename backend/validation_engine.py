"""Empirical landslide inventory validation pipeline (ROC/AUC, confusion matrix, spatial block split)."""

import math
from typing import Any

MIN_VERIFIED_INVENTORY_COUNT = 20


def filter_verified_inventory(inventory: list[dict[str, Any]] | None) -> tuple[list[dict[str, Any]], int]:
    """
    Separate verified/curated historical landslide records from auto-generated DEM hotspots.
    Returns (verified_events, synthetic_hotspot_count).
    """
    verified = []
    synthetic_count = 0
    for ev in inventory or []:
        name = str(ev.get("name") or "")
        notes = str(ev.get("notes") or "")
        if "DEM Hotspot" in name or "Auto-generated DEM hotspot" in notes:
            synthetic_count += 1
            continue
        if ev.get("lat") is None or ev.get("lng") is None:
            continue
        verified.append(ev)
    return verified, synthetic_count


def _binary_metrics_at_threshold(
    pos_scores: list[float],
    neg_scores: list[float],
    threshold: float,
) -> dict[str, Any]:
    tp = sum(1 for v in pos_scores if v >= threshold)
    fn = len(pos_scores) - tp
    fp = sum(1 for v in neg_scores if v >= threshold)
    tn = len(neg_scores) - fp

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    sensitivity = recall
    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    return {
        "threshold": round(threshold, 3),
        "confusionMatrix": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1Score": round(f1, 4),
        "sensitivity": round(sensitivity, 4),
        "specificity": round(specificity, 4),
    }


def _compute_roc_and_auc(pos_scores: list[float], neg_scores: list[float]) -> tuple[float | None, list[dict[str, float]]]:
    if not pos_scores or not neg_scores:
        return None, []
    thresholds = sorted(set(pos_scores + neg_scores + [0.0, 1.0]), reverse=True)
    points = [(0.0, 0.0)]
    for t in thresholds:
        tp = sum(1 for v in pos_scores if v >= t)
        fp = sum(1 for v in neg_scores if v >= t)
        tpr = tp / len(pos_scores)
        fpr = fp / len(neg_scores)
        points.append((fpr, tpr))
    points.append((1.0, 1.0))
    points.sort(key=lambda p: (p[0], p[1]))

    auc = 0.0
    for i in range(1, len(points)):
        x0, y0 = points[i - 1]
        x1, y1 = points[i]
        auc += (x1 - x0) * (y0 + y1) * 0.5

    curve = [{"fpr": round(p[0], 3), "tpr": round(p[1], 3)} for p in points]
    return round(auc, 4), curve


def run_landslide_validation(
    dem_grid: list[dict[str, Any]],
    inventory: list[dict[str, Any]] | None,
    score_key: str = "susceptibilityScore",
    classification_threshold: float = 0.55,
) -> dict[str, Any]:
    """
    Validate model scores against verified historical landslide inventory using
    spatially independent block holdout (to avoid spatial autocorrelation leakage).
    Explicitly returns unavailable if fewer than MIN_VERIFIED_INVENTORY_COUNT verified events exist.
    """
    verified, synthetic_count = filter_verified_inventory(inventory)
    active_cells = [
        c for c in (dem_grid or [])
        if c.get("inside", True) and not c.get("incomplete", False) and c.get(score_key) is not None
    ]

    if len(verified) < MIN_VERIFIED_INVENTORY_COUNT or len(active_cells) < 5:
        return {
            "available": False,
            "statusMessage": "Model validation unavailable — insufficient verified landslide inventory.",
            "verifiedEventCount": len(verified),
            "syntheticHotspotCount": synthetic_count,
            "minimumRequiredEvents": MIN_VERIFIED_INVENTORY_COUNT,
            "spatialValidationStrategy": "Spatially independent median-coordinate block split (not run)",
            "rocAuc": None,
            "rocCurve": [],
            "predictionRateCurve": [],
            "precision": None,
            "recall": None,
            "f1Score": None,
            "sensitivity": None,
            "specificity": None,
            "confusionMatrix": None,
            "spatialHoldoutMetrics": None,
        }

    # Map each verified landslide point to its nearest active backend cell
    pos_cell_ids = set()
    for pt in verified:
        nearest = min(
            active_cells,
            key=lambda c: math.hypot(float(pt["lat"]) - c["lat"], float(pt["lng"]) - c["lng"]),
        )
        pos_cell_ids.add(nearest["id"])

    pos_cells = [c for c in active_cells if c["id"] in pos_cell_ids]
    neg_cells = [c for c in active_cells if c["id"] not in pos_cell_ids]

    if not pos_cells or not neg_cells:
        return {
            "available": False,
            "statusMessage": "Model validation unavailable — insufficient spatial separation between event and non-event cells.",
            "verifiedEventCount": len(verified),
            "syntheticHotspotCount": synthetic_count,
            "minimumRequiredEvents": MIN_VERIFIED_INVENTORY_COUNT,
            "spatialValidationStrategy": "Spatially independent median-coordinate block split (not run)",
            "rocAuc": None,
            "rocCurve": [],
            "predictionRateCurve": [],
            "precision": None,
            "recall": None,
            "f1Score": None,
            "sensitivity": None,
            "specificity": None,
            "confusionMatrix": None,
            "spatialHoldoutMetrics": None,
        }

    pos_scores = [float(c[score_key]) for c in pos_cells]
    neg_scores = [float(c[score_key]) for c in neg_cells]

    roc_auc, roc_curve = _compute_roc_and_auc(pos_scores, neg_scores)
    overall_metrics = _binary_metrics_at_threshold(pos_scores, neg_scores, classification_threshold)

    # Spatially independent block split: split by median latitude of positive cells
    median_lat = sorted(c["lat"] for c in pos_cells)[len(pos_cells) // 2]
    holdout_pos = [float(c[score_key]) for c in pos_cells if c["lat"] >= median_lat]
    holdout_neg = [float(c[score_key]) for c in neg_cells if c["lat"] >= median_lat]
    if not holdout_pos or not holdout_neg:
        # Fallback to longitude split if latitude split is one-sided
        median_lng = sorted(c["lng"] for c in pos_cells)[len(pos_cells) // 2]
        holdout_pos = [float(c[score_key]) for c in pos_cells if c["lng"] >= median_lng]
        holdout_neg = [float(c[score_key]) for c in neg_cells if c["lng"] >= median_lng]

    holdout_auc, _ = _compute_roc_and_auc(holdout_pos, holdout_neg)
    holdout_metrics = (
        _binary_metrics_at_threshold(holdout_pos, holdout_neg, classification_threshold)
        if holdout_pos and holdout_neg
        else None
    )
    if holdout_metrics:
        holdout_metrics["rocAuc"] = holdout_auc
        holdout_metrics["positiveCount"] = len(holdout_pos)
        holdout_metrics["negativeCount"] = len(holdout_neg)

    # Prediction-rate curve: sort all active cells descending by score
    ranked = sorted(active_cells, key=lambda c: float(c[score_key]), reverse=True)
    pred_curve = []
    for pct_area in (10, 20, 30, 50, 75, 100):
        k = max(1, round((pct_area / 100.0) * len(ranked)))
        top_ids = {c["id"] for c in ranked[:k]}
        captured = sum(1 for cid in pos_cell_ids if cid in top_ids)
        pred_curve.append({
            "topAreaPct": pct_area,
            "capturedLandslidesPct": round((captured / len(pos_cell_ids)) * 100.0, 1),
        })

    return {
        "available": True,
        "statusMessage": f"Validated against {len(verified)} verified historical events (spatially independent block holdout).",
        "verifiedEventCount": len(verified),
        "nonEventSampleCount": len(neg_cells),
        "trainEventCount": len(pos_cells) - len(holdout_pos),
        "holdoutEventCount": len(holdout_pos),
        "syntheticHotspotCount": synthetic_count,
        "minimumRequiredEvents": MIN_VERIFIED_INVENTORY_COUNT,
        "spatialValidationStrategy": "Northern/Eastern spatial block holdout vs Southern/Western training block",
        "rocAuc": roc_auc,
        "rocCurve": roc_curve,
        "predictionRateCurve": pred_curve,
        "precision": overall_metrics["precision"],
        "recall": overall_metrics["recall"],
        "f1Score": overall_metrics["f1Score"],
        "sensitivity": overall_metrics["sensitivity"],
        "specificity": overall_metrics["specificity"],
        "confusionMatrix": overall_metrics["confusionMatrix"],
        "classificationThreshold": classification_threshold,
        "spatialHoldoutMetrics": holdout_metrics,
    }
