from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import (
    INSPECTION_RESULTS,
    Drawing,
    DrawingDimension,
    InspectionPlanItem,
    Instrument,
    User,
    utcnow,
)
from ..schemas import (
    InspectionPlanItemOut,
    InspectionPlanItemUpdate,
    InstrumentCreate,
    InstrumentOut,
    InstrumentUpdate,
)
from ..security import current_user, log_activity
from ..services.instruments import (
    default_method_for_dim,
    evaluate_measurement_result,
    seed_default_instruments,
    suggest_instrument_for_dimension,
)
from ..services.tolerance import resolve_dimension_tolerance

router = APIRouter(prefix="/api", tags=["inspection"])


def _plan_item_out(item: InspectionPlanItem) -> InspectionPlanItemOut:
    dim = item.dimension
    return InspectionPlanItemOut(
        id=item.id,
        drawing_id=item.drawing_id,
        dimension_id=item.dimension_id,
        item_no=dim.item_no if dim else 0,
        quantity=dim.quantity if (dim and dim.quantity) else 1,
        dim_type=dim.dim_type if dim else "",
        nominal=dim.nominal if dim else None,
        nominal_text=dim.nominal_text if dim else "",
        unit=dim.unit if dim else "mm",
        tol_source=dim.tol_source if dim else "",
        upper_tol=dim.upper_tol if dim else None,
        lower_tol=dim.lower_tol if dim else None,
        min_limit=dim.min_limit if dim else None,
        max_limit=dim.max_limit if dim else None,
        method=item.method,
        suggested_instrument_id=item.suggested_instrument_id,
        suggested_instrument_name=item.suggested_instrument.name if item.suggested_instrument else "",
        instrument_id=item.instrument_id,
        instrument_name=item.instrument.name if item.instrument else "",
        instrument_code=item.instrument.code if item.instrument else "",
        instrument_approved=item.instrument_approved,
        frequency=item.frequency,
        sample_size=item.sample_size,
        measured_value=item.measured_value,
        measured_text=item.measured_text,
        result=item.result,
        remarks=item.remarks,
    )


@router.get("/instruments", response_model=list[InstrumentOut])
def list_instruments(
    q: str = Query(default="", max_length=120),
    active_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    seed_default_instruments(db)
    stmt = select(Instrument).order_by(Instrument.code.asc())
    if active_only:
        stmt = stmt.where(Instrument.is_active.is_(True))
    rows = db.scalars(stmt).all()
    if q.strip():
        needle = q.strip().lower()
        rows = [
            r for r in rows
            if needle in r.code.lower()
            or needle in r.name.lower()
            or needle in r.category.lower()
            or needle in r.supported_types.lower()
        ]
    return rows


@router.post("/instruments", response_model=InstrumentOut, status_code=201)
def create_instrument(
    body: InstrumentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    code = body.code.strip().upper()
    if db.scalar(select(Instrument).where(Instrument.code == code)):
        raise HTTPException(409, f"Instrument code '{code}' already exists.")
    if body.range_max < body.range_min:
        raise HTTPException(400, "Max range must be greater than or equal to Min range.")

    ins = Instrument(
        code=code,
        name=body.name.strip(),
        category=body.category.strip().lower(),
        supported_types=body.supported_types.strip().lower(),
        range_min=body.range_min,
        range_max=body.range_max,
        unit=body.unit.strip() or "mm",
        resolution=body.resolution,
        min_tolerance_band=body.min_tolerance_band,
        calibration_due=body.calibration_due.strip(),
        notes=body.notes.strip(),
        is_active=True,
    )
    db.add(ins)
    db.commit()
    db.refresh(ins)
    log_activity(db, user, "instrument_added", f"Added instrument {ins.code} ({ins.name})")
    return ins


@router.patch("/instruments/{instrument_id}", response_model=InstrumentOut)
def update_instrument(
    instrument_id: int,
    body: InstrumentUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    ins = db.get(Instrument, instrument_id)
    if not ins:
        raise HTTPException(404, "Instrument not found.")
    data = body.model_dump(exclude_unset=True)
    if "code" in data and data["code"] is not None:
        new_code = data["code"].strip().upper()
        existing = db.scalar(select(Instrument).where(Instrument.code == new_code, Instrument.id != ins.id))
        if existing:
            raise HTTPException(409, f"Instrument code '{new_code}' is already in use.")
        data["code"] = new_code

    for k, v in data.items():
        setattr(ins, k, v.strip() if isinstance(v, str) else v)

    db.commit()
    db.refresh(ins)
    log_activity(db, user, "instrument_updated", f"Updated instrument {ins.code}")
    return ins


@router.get("/drawings/{drawing_id}/inspection-plan", response_model=list[InspectionPlanItemOut])
def get_inspection_plan(
    drawing_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")
    items = db.scalars(
        select(InspectionPlanItem)
        .join(DrawingDimension, InspectionPlanItem.dimension_id == DrawingDimension.id)
        .where(InspectionPlanItem.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc())
    ).all()
    return [_plan_item_out(i) for i in items]


@router.post("/drawings/{drawing_id}/inspection-plan/generate", response_model=list[InspectionPlanItemOut])
def generate_inspection_plan(
    drawing_id: int,
    frequency: str = Query(default="100% / First-Off"),
    sample_size: str = Query(default="5 pcs"),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")

    seed_default_instruments(db)
    instruments = db.scalars(select(Instrument).where(Instrument.is_active.is_(True))).all()

    dims = db.scalars(
        select(DrawingDimension)
        .where(DrawingDimension.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc())
    ).all()
    if not dims:
        raise HTTPException(400, "No dimensions found on this drawing. Extract or add dimensions first.")

    existing_by_dim = {
        row.dimension_id: row
        for row in db.scalars(
            select(InspectionPlanItem).where(InspectionPlanItem.drawing_id == drawing.id)
        ).all()
    }

    for dim in dims:
        if not dim.tol_source:
            resolve_dimension_tolerance(dim, drawing.general_tolerance)
        suggested = suggest_instrument_for_dimension(dim, instruments)
        row = existing_by_dim.get(dim.id)
        if row is None:
            row = InspectionPlanItem(
                drawing_id=drawing.id,
                dimension_id=dim.id,
                method=default_method_for_dim(dim),
                suggested_instrument_id=suggested.id if suggested else None,
                instrument_id=suggested.id if suggested else None,
                instrument_approved=False,
                frequency=frequency.strip() or "100% / First-Off",
                sample_size=sample_size.strip() or "5 pcs",
                result="PENDING",
            )
            db.add(row)
        else:
            row.suggested_instrument_id = suggested.id if suggested else row.suggested_instrument_id
            if not row.instrument_approved and suggested:
                row.instrument_id = suggested.id

    drawing.has_inspection_plan = True
    drawing.updated_at = utcnow()
    db.commit()

    items = db.scalars(
        select(InspectionPlanItem)
        .join(DrawingDimension, InspectionPlanItem.dimension_id == DrawingDimension.id)
        .where(InspectionPlanItem.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc())
    ).all()
    log_activity(
        db,
        user,
        "inspection_plan_generated",
        f"{drawing.drawing_no or drawing.original_filename}: {len(items)} inspection characteristics",
    )
    return [_plan_item_out(i) for i in items]


@router.patch("/drawings/{drawing_id}/inspection-plan/{plan_item_id}", response_model=InspectionPlanItemOut)
def update_inspection_plan_item(
    drawing_id: int,
    plan_item_id: int,
    body: InspectionPlanItemUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    item = db.get(InspectionPlanItem, plan_item_id)
    if not drawing or not item or item.drawing_id != drawing.id:
        raise HTTPException(404, "Inspection plan item not found.")

    data = body.model_dump(exclude_unset=True)
    if "result" in data and data["result"] not in INSPECTION_RESULTS:
        raise HTTPException(400, f"Result must be one of: {', '.join(INSPECTION_RESULTS)}.")
    if "instrument_id" in data and data["instrument_id"] is not None:
        if not db.get(Instrument, data["instrument_id"]):
            raise HTTPException(404, "Selected instrument not found.")
        if "instrument_approved" not in data:
            item.instrument_approved = False

    for k, v in data.items():
        setattr(item, k, v.strip() if isinstance(v, str) else v)

    if data.get("instrument_approved") is True:
        item.approved_by = user.id
    elif data.get("instrument_approved") is False:
        item.approved_by = None

    if "measured_value" in data and "result" not in data:
        item.result = evaluate_measurement_result(item.dimension, item.measured_value)
        if item.measured_value is not None and not item.measured_text:
            item.measured_text = str(item.measured_value)
        item.inspected_by = user.id if item.measured_value is not None else None

    all_items = db.scalars(
        select(InspectionPlanItem).where(InspectionPlanItem.drawing_id == drawing.id)
    ).all()
    if all_items and all(x.result in ("OK", "NG") for x in all_items):
        drawing.status = "completed"

    drawing.updated_at = utcnow()
    db.commit()
    db.refresh(item)
    return _plan_item_out(item)


@router.post("/drawings/{drawing_id}/inspection-plan/approve-instruments", response_model=list[InspectionPlanItemOut])
def approve_all_instruments(
    drawing_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")

    items = db.scalars(
        select(InspectionPlanItem)
        .join(DrawingDimension, InspectionPlanItem.dimension_id == DrawingDimension.id)
        .where(InspectionPlanItem.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc())
    ).all()

    count = 0
    for item in items:
        if item.instrument_id and not item.instrument_approved:
            item.instrument_approved = True
            item.approved_by = user.id
            count += 1

    drawing.updated_at = utcnow()
    db.commit()
    log_activity(
        db,
        user,
        "instruments_approved",
        f"{drawing.drawing_no or drawing.original_filename}: approved {count} instruments",
    )
    return [_plan_item_out(i) for i in items]
