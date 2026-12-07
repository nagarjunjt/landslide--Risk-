"""Analytic Hierarchy Process (AHP) pairwise matrix validation, eigenvector weights & Saaty CR."""

import math
from typing import Any

# Standard Saaty Random Consistency Index (RI) for matrix sizes n = 1..10
RI_TABLE = {
    1: 0.00,
    2: 0.00,
    3: 0.58,
    4: 0.90,
    5: 1.12,
    6: 1.24,
    7: 1.32,
    8: 1.41,
    9: 1.45,
    10: 1.49,
}

DEFAULT_STATIC_CRITERIA = [
    {
        "key": "slope",
        "label": "Terrain Slope Gradient",
        "source": "Copernicus 90m DEM (finite difference)",
        "is_proxy": False,
        "standardization": "piecewise_nonlinear_slope_v1",
    },
    {
        "key": "elevation",
        "label": "Relative Relief / Elevation",
        "source": "Copernicus 90m DEM",
        "is_proxy": False,
        "standardization": "normalized_relief_v1",
    },
    {
        "key": "drainage",
        "label": "Topographic Drainage Convergence",
        "source": "Copernicus 90m DEM (4-neighbor Laplacian)",
        "is_proxy": False,
        "standardization": "concave_convergence_v1",
    },
    {
        "key": "lulc_proxy",
        "label": "Land Use / Land Cover (Spatial Proxy)",
        "source": "Deterministic spatial proxy (not real LULC raster)",
        "is_proxy": True,
        "standardization": "slope_spatial_proxy_v1",
    },
    {
        "key": "geology_proxy",
        "label": "Lithology / Geology (Spatial Proxy)",
        "source": "Deterministic spatial proxy (not real lithology raster)",
        "is_proxy": True,
        "standardization": "relief_spatial_proxy_v1",
    },
]

DEFAULT_CRITERIA_KEYS = [c["key"] for c in DEFAULT_STATIC_CRITERIA]

# Consistent 5x5 Saaty Pairwise Comparison Matrix for static landslide susceptibility
DEFAULT_PAIRWISE_MATRIX = [
    [1.0, 3.0, 3.0, 2.0, 2.0],
    [1.0 / 3.0, 1.0, 1.0, 0.5, 0.5],
    [1.0 / 3.0, 1.0, 1.0, 0.5, 0.5],
    [0.5, 2.0, 2.0, 1.0, 1.0],
    [0.5, 2.0, 2.0, 1.0, 1.0],
]


class AHPConsistencyError(ValueError):
    """Raised when a pairwise comparison matrix fails Saaty CR consistency threshold."""

    def __init__(self, cr: float, ci: float, threshold: float, message: str):
        super().__init__(message)
        self.cr = cr
        self.ci = ci
        self.threshold = threshold


def validate_pairwise_matrix(
    criteria: list[str],
    matrix: list[list[float]],
    *,
    diag_tol: float = 1e-6,
    recip_tol: float = 1e-3,
) -> list[list[float]]:
    """Validate that the pairwise matrix is square, positive, unit-diagonal, and reciprocal."""
    if not criteria or not isinstance(criteria, list):
        raise ValueError("Criteria list must be non-empty.")
    n = len(criteria)
    if n > 10:
        raise ValueError("AHP matrix size > 10 is not supported by standard Saaty RI table.")
    if not isinstance(matrix, list) or len(matrix) != n:
        raise ValueError(f"Pairwise matrix must have {n} rows matching criteria count.")

    cleaned: list[list[float]] = []
    for i in range(n):
        row = matrix[i]
        if not isinstance(row, list) or len(row) != n:
            raise ValueError(f"Row {i} must have {n} columns.")
        c_row: list[float] = []
        for j in range(n):
            val = float(row[j])
            if not math.isfinite(val) or val <= 0.0:
                raise ValueError(f"Matrix entry ({i},{j}) must be a finite positive number.")
            if i == j and abs(val - 1.0) > diag_tol:
                raise ValueError(f"Diagonal entry ({i},{j}) must equal 1.0 (got {val}).")
            c_row.append(val)
        cleaned.append(c_row)

    for i in range(n):
        for j in range(i + 1, n):
            prod = cleaned[i][j] * cleaned[j][i]
            if abs(prod - 1.0) > recip_tol:
                raise ValueError(
                    f"Reciprocal constraint violated at ({i},{j}) and ({j},{i}): "
                    f"{cleaned[i][j]} * {cleaned[j][i]} = {prod:.5f} != 1.0"
                )
    return cleaned


def compute_ahp(
    criteria: list[str],
    matrix: list[list[float]],
    *,
    cr_threshold: float = 0.10,
    allow_inconsistent_override: bool = False,
) -> dict[str, Any]:
    """
    Compute principal eigenvector priority weights, lambda_max, CI, and CR using Saaty AHP.
    Rejects inconsistent matrices (CR > cr_threshold) unless allow_inconsistent_override=True.
    """
    mat = validate_pairwise_matrix(criteria, matrix)
    n = len(criteria)

    if n == 1:
        return {
            "criteria": list(criteria),
            "matrix": mat,
            "weights": {criteria[0]: 1.0},
            "lambdaMax": 1.0,
            "ci": 0.0,
            "ri": 0.0,
            "cr": 0.0,
            "crThreshold": cr_threshold,
            "isConsistent": True,
            "overrideUsed": False,
            "note": "1x1 matrix: consistency ratio not applicable.",
        }

    # Principal right eigenvector via power iteration
    w = [1.0 / n] * n
    for _ in range(120):
        next_w = [sum(mat[i][j] * w[j] for j in range(n)) for i in range(n)]
        s = sum(next_w) or 1.0
        next_w = [v / s for v in next_w]
        if max(abs(next_w[k] - w[k]) for k in range(n)) < 1e-12:
            w = next_w
            break
        w = next_w

    # Normalize weights cleanly to sum to 1.0
    total = sum(w) or 1.0
    w = [v / total for v in w]

    # Compute lambda_max = average of (A * w)_i / w_i
    aw = [sum(mat[i][j] * w[j] for j in range(n)) for i in range(n)]
    lambda_max = sum(aw[i] / max(1e-12, w[i]) for i in range(n)) / n

    if n == 2:
        ci = 0.0
        ri = 0.0
        cr = 0.0
        is_consistent = True
    else:
        ci = max(0.0, (lambda_max - n) / (n - 1))
        ri = RI_TABLE[n]
        cr = ci / ri
        is_consistent = cr <= cr_threshold

    weights_dict = {criteria[i]: round(w[i], 6) for i in range(n)}
    # Correct tiny float rounding drift on the largest weight so sum == 1.000000
    diff = round(1.0 - sum(weights_dict.values()), 6)
    if diff != 0.0:
        max_k = max(criteria, key=lambda k: weights_dict[k])
        weights_dict[max_k] = round(weights_dict[max_k] + diff, 6)

    cr_rounded = round(cr, 4)
    ci_rounded = round(ci, 4)

    if not is_consistent and not allow_inconsistent_override:
        raise AHPConsistencyError(
            cr=cr_rounded,
            ci=ci_rounded,
            threshold=cr_threshold,
            message=(
                f"Pairwise comparison matrix is inconsistent: CR = {cr_rounded:.4f} exceeds "
                f"threshold {cr_threshold:.2f} (CI = {ci_rounded:.4f}). "
                "Revise pairwise judgments or pass allowInconsistentOverride=true for research."
            ),
        )

    return {
        "criteria": list(criteria),
        "matrix": mat,
        "weights": weights_dict,
        "lambdaMax": round(lambda_max, 5),
        "ci": ci_rounded,
        "ri": RI_TABLE[n],
        "cr": cr_rounded,
        "crThreshold": cr_threshold,
        "isConsistent": is_consistent,
        "overrideUsed": bool(not is_consistent and allow_inconsistent_override),
        "note": (
            "Consistent Saaty pairwise matrix (CR <= threshold)."
            if is_consistent
            else f"Inconsistent matrix accepted via explicit research override (CR = {cr_rounded:.4f} > {cr_threshold:.2f})."
        ),
    }


def matrix_from_weights(criteria: list[str], weights: dict[str, float]) -> list[list[float]]:
    """
    Construct a perfectly consistent (CR = 0) reciprocal pairwise matrix a_ij = w_i / w_j
    from positive criterion weights. Useful when converting legacy slider weights into a valid matrix.
    """
    vals = [max(0.01, float(weights.get(k, 0.1))) for k in criteria]
    n = len(criteria)
    return [[round(vals[i] / vals[j], 6) if i != j else 1.0 for j in range(n)] for i in range(n)]
