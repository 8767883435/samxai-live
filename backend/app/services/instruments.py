"""
Shop-Floor Instrument Database & Rule-Based Suggestion Engine.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import DrawingDimension, Instrument

DEFAULT_INSTRUMENTS = [
    {
        "code": "INS-VC-150",
        "name": "Digital Vernier Caliper (0–150 mm)",
        "category": "caliper",
        "supported_types": "linear,diameter,chamfer",
        "range_min": 0.0,
        "range_max": 150.0,
        "unit": "mm",
        "resolution": 0.01,
        "min_tolerance_band": 0.08,
        "notes": "General external, internal, step & depth measurements",
    },
    {
        "code": "INS-VC-300",
        "name": "Digital Vernier Caliper (0–300 mm)",
        "category": "caliper",
        "supported_types": "linear,diameter,chamfer",
        "range_min": 0.0,
        "range_max": 300.0,
        "unit": "mm",
        "resolution": 0.01,
        "min_tolerance_band": 0.10,
        "notes": "Medium-range linear and OD/ID dimensions",
    },
    {
        "code": "INS-MIC-25",
        "name": "Outside Micrometer (0–25 mm)",
        "category": "micrometer",
        "supported_types": "linear,diameter",
        "range_min": 0.0,
        "range_max": 25.0,
        "unit": "mm",
        "resolution": 0.001,
        "min_tolerance_band": 0.005,
        "notes": "Tight-tolerance shaft OD and thickness features",
    },
    {
        "code": "INS-MIC-50",
        "name": "Outside Micrometer (25–50 mm)",
        "category": "micrometer",
        "supported_types": "linear,diameter",
        "range_min": 25.0,
        "range_max": 50.0,
        "unit": "mm",
        "resolution": 0.001,
        "min_tolerance_band": 0.005,
        "notes": "Tight-tolerance OD / width features 25–50 mm",
    },
    {
        "code": "INS-BG-50",
        "name": "Dial Bore Gauge (18–50 mm)",
        "category": "bore_gauge",
        "supported_types": "diameter",
        "range_min": 18.0,
        "range_max": 50.0,
        "unit": "mm",
        "resolution": 0.002,
        "min_tolerance_band": 0.008,
        "notes": "Precision internal bore diameter & ovality",
    },
    {
        "code": "INS-HG-300",
        "name": "Digital Height Gauge + Surface Plate (0–300 mm)",
        "category": "height_gauge",
        "supported_types": "linear,gdt",
        "range_min": 0.0,
        "range_max": 300.0,
        "unit": "mm",
        "resolution": 0.005,
        "min_tolerance_band": 0.02,
        "notes": "Step heights, parallelism & flatness with dial test indicator",
    },
    {
        "code": "INS-CMM-01",
        "name": "Coordinate Measuring Machine (CMM)",
        "category": "cmm",
        "supported_types": "linear,diameter,radius,angle,gdt",
        "range_min": 0.0,
        "range_max": 1000.0,
        "unit": "mm",
        "resolution": 0.001,
        "min_tolerance_band": 0.003,
        "notes": "True position, profile, perpendicularity & multi-datum GD&T",
    },
    {
        "code": "INS-THG-01",
        "name": "Thread Plug / Ring Gauge Set (Go / No-Go)",
        "category": "thread_gauge",
        "supported_types": "thread",
        "range_min": 1.0,
        "range_max": 100.0,
        "unit": "mm",
        "resolution": 0.01,
        "min_tolerance_band": 0.01,
        "notes": "Attribute Go/No-Go thread pitch & major/minor verification",
    },
    {
        "code": "INS-RAD-01",
        "name": "Radius & Fillet Gauge Set (R0.5–R25)",
        "category": "radius_gauge",
        "supported_types": "radius,chamfer",
        "range_min": 0.5,
        "range_max": 25.0,
        "unit": "mm",
        "resolution": 0.25,
        "min_tolerance_band": 0.15,
        "notes": "Leaf comparison for fillets, external radii & chamfers",
    },
    {
        "code": "INS-ANG-01",
        "name": "Universal Bevel Protractor (0–360°)",
        "category": "protractor",
        "supported_types": "angle,chamfer",
        "range_min": 0.0,
        "range_max": 360.0,
        "unit": "deg",
        "resolution": 0.0833,
        "min_tolerance_band": 0.15,
        "notes": "Angular dimensions and 45° chamfer angles",
    },
    {
        "code": "INS-SRF-01",
        "name": "Surface Roughness Tester (Stylus Ra/Rz)",
        "category": "surface_tester",
        "supported_types": "surface_finish",
        "range_min": 0.05,
        "range_max": 50.0,
        "unit": "µm",
        "resolution": 0.01,
        "min_tolerance_band": 0.05,
        "notes": "Surface texture Ra / Rz stylus measurement",
    },
    {
        "code": "INS-VIS-01",
        "name": "Visual & Document Verification",
        "category": "visual",
        "supported_types": "note,chamfer",
        "range_min": 0.0,
        "range_max": 10000.0,
        "unit": "mm",
        "resolution": 1.0,
        "min_tolerance_band": 1.0,
        "notes": "General notes, deburr, finish & visual workmanship check",
    },
]


def seed_default_instruments(db: Session) -> None:
    if (db.scalar(select(func.count(Instrument.id))) or 0) == 0:
        for item in DEFAULT_INSTRUMENTS:
            db.add(Instrument(**item))
        db.commit()


def default_method_for_dim(dim: DrawingDimension) -> str:
    mapping = {
        "linear": "Direct Linear Measurement",
        "diameter": "Internal / External Diameter Check",
        "radius": "Radius / Profile Comparison",
        "angle": "Angular Measurement",
        "thread": "Go / No-Go Thread Gauge Check",
        "chamfer": "Chamfer / Edge Break Check",
        "gdt": "Geometric Tolerance (GD&T) Verification",
        "surface_finish": "Surface Roughness Stylus Check",
        "note": "Visual & Process Note Verification",
    }
    return mapping.get(dim.dim_type, "Dimensional Measurement")


def suggest_instrument_for_dimension(dim: DrawingDimension, instruments: list[Instrument]) -> Optional[Instrument]:
    active = [ins for ins in instruments if ins.is_active]
    if not active:
        return None

    tol_span: Optional[float] = None
    if dim.upper_tol is not None and dim.lower_tol is not None:
        tol_span = abs(dim.upper_tol - dim.lower_tol)
    elif dim.upper_tol is not None:
        tol_span = abs(dim.upper_tol)

    nom = abs(dim.nominal) if dim.nominal is not None else None

    candidates: list[tuple[int, float, Instrument]] = []
    for ins in active:
        types = {t.strip().lower() for t in (ins.supported_types or "").split(",") if t.strip()}
        if dim.dim_type not in types:
            continue

        in_range = True
        if nom is not None:
            in_range = (ins.range_min <= nom <= ins.range_max)

        tol_ok = True
        if tol_span is not None and tol_span > 0:
            tol_ok = (ins.min_tolerance_band <= tol_span * 1.1)

        score = 0
        if in_range:
            score += 100
        if tol_ok:
            score += 50
        if ins.category != "cmm":
            score += 10
        if dim.dim_type == "gdt" and ins.category == "cmm":
            score += 25

        span = max(0.1, ins.range_max - ins.range_min)
        candidates.append((score, -span, ins))

    if not candidates:
        return None

    candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return candidates[0][2]


def evaluate_measurement_result(dim: DrawingDimension, measured: Optional[float]) -> str:
    if measured is None:
        return "PENDING"
    if dim.min_limit is not None and dim.max_limit is not None:
        return "OK" if (dim.min_limit - 1e-9 <= measured <= dim.max_limit + 1e-9) else "NG"
    if dim.max_limit is not None:
        return "OK" if measured <= dim.max_limit + 1e-9 else "NG"
    if dim.min_limit is not None:
        return "OK" if measured >= dim.min_limit - 1e-9 else "NG"
    return "OK"
