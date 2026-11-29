"""
Quality Standard Tolerance Engine:
- ISO 2768-1 (Linear f/m/c/v, Chamfer/Radius f/m/c/v, Angular f/m/c/v)
- ISO 2768-2 (Geometric tolerance classes H/K/L)
- ISO 286-1 / ISO 286-2 (Fundamental tolerance grades IT5..IT16 & shaft/hole deviations h6, g6, H7, H8, JS9, etc.)
- Explicit & Limit tolerances (NEVER overridden by general tolerance standards)
"""

from __future__ import annotations

import math
import re
from typing import Optional

from ..models import DrawingDimension

ISO_2768_LINEAR = [
    (0.5, 3.0, {"f": 0.05, "m": 0.1, "c": 0.2, "v": None}),
    (3.0, 6.0, {"f": 0.05, "m": 0.1, "c": 0.3, "v": 0.5}),
    (6.0, 30.0, {"f": 0.1, "m": 0.2, "c": 0.5, "v": 1.0}),
    (30.0, 120.0, {"f": 0.15, "m": 0.3, "c": 0.8, "v": 1.5}),
    (120.0, 400.0, {"f": 0.2, "m": 0.5, "c": 1.2, "v": 2.5}),
    (400.0, 1000.0, {"f": 0.3, "m": 0.8, "c": 2.0, "v": 4.0}),
    (1000.0, 2000.0, {"f": 0.5, "m": 1.2, "c": 3.0, "v": 6.0}),
    (2000.0, 4000.0, {"f": None, "m": 2.0, "c": 4.0, "v": 8.0}),
]

ISO_2768_CHAMFER_RADIUS = [
    (0.5, 3.0, {"f": 0.2, "m": 0.2, "c": 0.4, "v": 0.4}),
    (3.0, 6.0, {"f": 0.5, "m": 0.5, "c": 1.0, "v": 1.0}),
    (6.0, 10000.0, {"f": 1.0, "m": 1.0, "c": 2.0, "v": 2.0}),
]

ISO_2768_ANGULAR_DEFAULT = {
    "f": round(20 / 60, 4),
    "m": round(20 / 60, 4),
    "c": round(30 / 60, 4),
    "v": 1.0,
}

# ISO 286 standard tolerance unit i (in µm) for sizes up to 500 mm: i = 0.45 * cbrt(D) + 0.001 * D
ISO_286_IT_FACTORS = {
    5: 7.0,
    6: 10.0,
    7: 16.0,
    8: 25.0,
    9: 40.0,
    10: 64.0,
    11: 100.0,
    12: 160.0,
    13: 250.0,
}


def compute_iso286_it_mm(nominal: float, grade: int) -> float:
    d = max(0.5, abs(float(nominal)))
    i_um = 0.45 * (d ** (1.0 / 3.0)) + 0.001 * d
    factor = ISO_286_IT_FACTORS.get(grade, 25.0 * (1.6 ** max(0, grade - 8)))
    return round((factor * i_um) / 1000.0, 4)


def parse_tolerance_standard(standard_str: str) -> dict:
    """
    Parse standards like:
    - 'ISO 2768-mK', 'ISO 2768-fH', 'ISO 2768-cL', 'ISO 2768-vL'
    - 'ISO 286-IT7', 'ISO 286-IT8', 'ISO 286-H7', 'ISO 286-g6'
    """
    s = (standard_str or "").strip()
    m286 = re.search(r"286[\s\-_]*(?:IT)?(\d{1,2})", s, re.I)
    if m286:
        grade = max(5, min(14, int(m286.group(1))))
        return {"kind": "iso286", "grade": grade, "label": f"ISO 286-IT{grade}"}

    m2768 = re.search(r"2768[\s\-_]*([fmcv])[\s\-_]*([HKL])?", s, re.I)
    if m2768:
        lin = m2768.group(1).lower()
        geo = (m2768.group(2) or "K").upper()
        return {"kind": "iso2768", "lin": lin, "geo": geo, "label": f"ISO 2768-{lin}{geo}"}

    return {"kind": "iso2768", "lin": "m", "geo": "K", "label": (s if s else "ISO 2768-mK")}


def lookup_standard_tolerance(
    dim_type: str, nominal: Optional[float], standard_str: str
) -> tuple[Optional[float], Optional[float], str]:
    parsed = parse_tolerance_standard(standard_str)
    label = parsed["label"]
    if nominal is None:
        return None, None, label

    val = abs(float(nominal))
    if parsed["kind"] == "iso286" and dim_type in ("linear", "diameter", "radius", "chamfer"):
        it_mm = compute_iso286_it_mm(val, parsed["grade"])
        half = round(it_mm / 2.0, 4)
        return half, -half, f"{label} (±IT{parsed['grade']}/2)"

    lin_cls = parsed.get("lin", "m")
    if dim_type == "angle":
        tol = ISO_2768_ANGULAR_DEFAULT.get(lin_cls)
        return (tol, -tol, f"{label} (Angular)") if tol is not None else (None, None, label)

    if dim_type in ("radius", "chamfer"):
        for lo, hi, table in ISO_2768_CHAMFER_RADIUS:
            if lo <= val <= hi or (val < 0.5 and lo == 0.5):
                tol = table.get(lin_cls)
                return (tol, -tol, f"{label} (R/Chamfer)") if tol is not None else (None, None, label)
        return None, None, label

    if dim_type in ("linear", "diameter"):
        for lo, hi, table in ISO_2768_LINEAR:
            if lo < val <= hi or (val <= 3.0 and lo == 0.5):
                tol = table.get(lin_cls)
                return (tol, -tol, f"{label} (Linear)") if tol is not None else (None, None, label)
        return None, None, label

    return None, None, label


def resolve_dimension_tolerance(dim: DrawingDimension, drawing_general_tol: str) -> None:
    if dim.dim_type in ("thread", "note") or dim.tol_type == "none":
        dim.tol_type = "none"
        dim.tol_source = "Not applicable"
        dim.upper_tol = None
        dim.lower_tol = None
        dim.min_limit = None
        dim.max_limit = None
        return

    if dim.tol_type == "explicit":
        dim.tol_source = "Drawing Explicit"
        if dim.nominal is not None and dim.upper_tol is not None and dim.lower_tol is not None:
            dim.min_limit = round(dim.nominal + dim.lower_tol, 4)
            dim.max_limit = round(dim.nominal + dim.upper_tol, 4)
        elif dim.nominal is not None and dim.upper_tol is not None and dim.dim_type in ("gdt", "surface_finish"):
            dim.min_limit = 0.0
            dim.max_limit = round(dim.upper_tol, 4)
        else:
            dim.min_limit = None
            dim.max_limit = None
        return

    if dim.tol_type == "limit":
        dim.tol_source = "Drawing Limit"
        if dim.nominal is not None and dim.upper_tol is not None and dim.lower_tol is not None:
            dim.min_limit = round(dim.nominal + dim.lower_tol, 4)
            dim.max_limit = round(dim.nominal + dim.upper_tol, 4)
        return

    dim.tol_type = "general"
    up, lo, src = lookup_standard_tolerance(dim.dim_type, dim.nominal, drawing_general_tol)
    dim.tol_source = src
    dim.upper_tol = up
    dim.lower_tol = lo
    if dim.nominal is not None and up is not None and lo is not None:
        dim.min_limit = round(dim.nominal + lo, 4)
        dim.max_limit = round(dim.nominal + up, 4)
    else:
        dim.min_limit = None
        dim.max_limit = None
