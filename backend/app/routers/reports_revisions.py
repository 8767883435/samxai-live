import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import TEMPLATE_DIR, UPLOAD_DIR
from ..database import get_db
from ..models import Drawing, DrawingDimension, InspectionPlanItem, User, utcnow
from ..security import current_user, log_activity
from ..services.reporting import (
    build_ballooned_drawing_pdf,
    build_dimension_excel,
    build_final_inspection_report_pdf,
    build_inspection_plan_excel,
)
from ..services.tolerance import resolve_dimension_tolerance

router = APIRouter(prefix="/api", tags=["reports_and_revisions"])


def _safe_slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", (s or "drawing").strip()).strip("_") or "drawing"


def _resolve_template_path(drawing: Drawing) -> Path | None:
    if not drawing.template_path:
        return None
    p = (TEMPLATE_DIR / drawing.template_path).resolve()
    if p.parent == TEMPLATE_DIR.resolve() and p.is_file():
        return p
    return None


@router.post("/drawings/{drawing_id}/inspection-template")
async def upload_inspection_template(
    drawing_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")

    orig_name = Path(file.filename or "template.xlsx").name
    ext = Path(orig_name).suffix.lower()
    if ext != ".xlsx":
        raise HTTPException(400, "Upload a valid .xlsx Excel template file.")

    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Uploaded Excel template is empty.")

    old_path = _resolve_template_path(drawing)
    if old_path:
        old_path.unlink(missing_ok=True)

    stored_name = f"{uuid.uuid4().hex}.xlsx"
    (TEMPLATE_DIR / stored_name).write_bytes(raw)
    drawing.template_path = stored_name
    drawing.template_filename = orig_name[:260]
    drawing.updated_at = utcnow()
    db.commit()

    log_activity(db, user, "template_uploaded", f"{drawing.drawing_no}: {orig_name}")
    return {"ok": True, "template_filename": drawing.template_filename}


@router.get("/drawings/{drawing_id}/reports/ballooned-pdf")
def export_ballooned_pdf(
    drawing_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing or not drawing.file_path:
        raise HTTPException(404, "Drawing not found.")
    path = (UPLOAD_DIR / drawing.file_path).resolve()
    if path.parent != UPLOAD_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "Drawing file missing on disk.")

    pdf_bytes = build_ballooned_drawing_pdf(drawing, path)
    fname = f"{_safe_slug(drawing.drawing_no)}_Rev{_safe_slug(drawing.revision)}_Ballooned.pdf"
    log_activity(db, user, "report_exported", f"Ballooned PDF: {fname}")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/drawings/{drawing_id}/reports/dimensions-excel")
def export_dimensions_excel(
    drawing_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")
    for d in drawing.dimensions or []:
        if not d.tol_source:
            resolve_dimension_tolerance(d, drawing.general_tolerance)
    db.commit()

    xlsx_bytes = build_dimension_excel(drawing)
    fname = f"{_safe_slug(drawing.drawing_no)}_Rev{_safe_slug(drawing.revision)}_Dimensions.xlsx"
    log_activity(db, user, "report_exported", f"Dimension Excel: {fname}")
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/drawings/{drawing_id}/reports/inspection-plan-excel")
def export_inspection_plan_excel(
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

    tpl_path = _resolve_template_path(drawing)
    xlsx_bytes = build_inspection_plan_excel(drawing, items, template_path=tpl_path)
    base_name = Path(drawing.template_filename).stem if drawing.template_filename else f"{_safe_slug(drawing.drawing_no)}_Rev{_safe_slug(drawing.revision)}_InspectionPlan"
    fname = f"{_safe_slug(base_name)}_Filled.xlsx" if drawing.template_filename else f"{base_name}.xlsx"
    log_activity(db, user, "report_exported", f"Inspection Plan Excel: {fname}")
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/drawings/{drawing_id}/reports/final-report-pdf")
def export_final_inspection_pdf(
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

    pdf_bytes = build_final_inspection_report_pdf(
        drawing,
        items,
        inspector_name=user.full_name or user.username,
    )
    fname = f"{_safe_slug(drawing.drawing_no)}_Rev{_safe_slug(drawing.revision)}_FinalInspectionReport.pdf"
    log_activity(db, user, "report_exported", f"Final Inspection Report PDF: {fname}")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


def _dim_signature(d: DrawingDimension) -> tuple:
    if d.nominal is not None and d.dim_type not in ("note",):
        return (d.dim_type, round(float(d.nominal), 3))
    return (d.dim_type, re.sub(r"\s+", "", (d.nominal_text or d.raw_text).lower()))


def _dim_snapshot(d: DrawingDimension) -> dict:
    return {
        "id": d.id,
        "item_no": d.item_no,
        "quantity": d.quantity or 1,
        "dim_type": d.dim_type,
        "nominal": d.nominal,
        "nominal_text": d.nominal_text or d.raw_text,
        "unit": d.unit,
        "tol_type": d.tol_type,
        "tol_source": d.tol_source,
        "upper_tol": d.upper_tol,
        "lower_tol": d.lower_tol,
        "min_limit": d.min_limit,
        "max_limit": d.max_limit,
        "zone_or_note": d.zone_or_note,
    }


@router.get("/revisions/compare")
def compare_revisions(
    base_id: int = Query(...),
    new_id: int = Query(...),
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    base_dwg = db.get(Drawing, base_id)
    new_dwg = db.get(Drawing, new_id)
    if not base_dwg or not new_dwg:
        raise HTTPException(404, "One or both drawings selected for comparison were not found.")
    if base_dwg.id == new_dwg.id:
        raise HTTPException(400, "Select two different revisions to compare.")

    base_dims = list(base_dwg.dimensions or [])
    new_dims = list(new_dwg.dimensions or [])

    meta_changes = []
    for field, label in [
        ("material", "Material"),
        ("thickness", "Thickness / Stock"),
        ("general_tolerance", "General Tolerance"),
        ("part_no", "Part Number"),
        ("part_name", "Part Name"),
        ("notes", "Drawing Notes"),
    ]:
        v_old = (getattr(base_dwg, field) or "").strip()
        v_new = (getattr(new_dwg, field) or "").strip()
        if v_old != v_new:
            meta_changes.append({"field": label, "previous": v_old or "—", "current": v_new or "—"})

    base_buckets: dict[tuple, list[DrawingDimension]] = {}
    for bd in base_dims:
        base_buckets.setdefault(_dim_signature(bd), []).append(bd)

    matched_base_ids: set[int] = set()
    diffs = []

    for nd in new_dims:
        sig = _dim_signature(nd)
        bucket = base_buckets.get(sig, [])
        if bucket:
            bd = bucket.pop(0)
            matched_base_ids.add(bd.id)
            reasons = []
            if (bd.quantity or 1) != (nd.quantity or 1):
                reasons.append(f"Qty: {bd.quantity or 1}x → {nd.quantity or 1}x")
            if (bd.nominal_text or "") != (nd.nominal_text or ""):
                reasons.append(f"Callout: '{bd.nominal_text}' → '{nd.nominal_text}'")
            if bd.tol_type != nd.tol_type:
                reasons.append(f"Tol. class: {bd.tol_type} → {nd.tol_type}")
            if bd.upper_tol != nd.upper_tol or bd.lower_tol != nd.lower_tol:
                reasons.append(
                    f"Tolerance: ({bd.upper_tol}/{bd.lower_tol}) → ({nd.upper_tol}/{nd.lower_tol})"
                )
            if (bd.zone_or_note or "").strip() != (nd.zone_or_note or "").strip():
                reasons.append(f"Note/Datum: '{bd.zone_or_note}' → '{nd.zone_or_note}'")

            diffs.append({
                "status": "changed" if reasons else "unchanged",
                "reasons": reasons,
                "previous": _dim_snapshot(bd),
                "current": _dim_snapshot(nd),
            })
        else:
            diffs.append({
                "status": "added",
                "reasons": ["New dimension/note added in this revision"],
                "previous": None,
                "current": _dim_snapshot(nd),
            })

    for bd in base_dims:
        if bd.id not in matched_base_ids:
            diffs.append({
                "status": "deleted",
                "reasons": ["Removed in new revision"],
                "previous": _dim_snapshot(bd),
                "current": None,
            })

    summary = {
        "added": sum(1 for x in diffs if x["status"] == "added"),
        "deleted": sum(1 for x in diffs if x["status"] == "deleted"),
        "changed": sum(1 for x in diffs if x["status"] == "changed"),
        "unchanged": sum(1 for x in diffs if x["status"] == "unchanged"),
    }

    return {
        "base_drawing": {
            "id": base_dwg.id,
            "drawing_no": base_dwg.drawing_no,
            "revision": base_dwg.revision or "0",
            "status": base_dwg.status,
        },
        "new_drawing": {
            "id": new_dwg.id,
            "drawing_no": new_dwg.drawing_no,
            "revision": new_dwg.revision or "0",
            "status": new_dwg.status,
            "revision_approved": new_dwg.revision_approved,
            "revision_approved_by_name": (
                (new_dwg.revision_approver.full_name or new_dwg.revision_approver.username)
                if new_dwg.revision_approver
                else ""
            ),
            "revision_approved_at": (
                new_dwg.revision_approved_at.isoformat() + "Z" if new_dwg.revision_approved_at else None
            ),
        },
        "summary": summary,
        "meta_changes": meta_changes,
        "items": diffs,
    }


@router.post("/drawings/{drawing_id}/approve-revision")
def approve_drawing_revision(
    drawing_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")
    drawing.revision_approved = True
    drawing.revision_approved_by = user.id
    drawing.revision_approved_at = utcnow()
    drawing.updated_at = utcnow()
    db.commit()
    log_activity(
        db,
        user,
        "revision_approved",
        f"Approved {drawing.drawing_no or drawing.original_filename} (Rev {drawing.revision})",
    )
    return {
        "ok": True,
        "revision_approved": True,
        "revision_approved_by_name": user.full_name or user.username,
        "revision_approved_at": drawing.revision_approved_at.isoformat() + "Z",
    }
