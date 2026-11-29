import gc
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import UPLOAD_DIR
from ..database import get_db
from ..models import DIM_TYPES, TOL_TYPES, Drawing, DrawingDimension, User, utcnow
from ..schemas import CropOcrRequest, DimensionCreate, DimensionOut, DimensionUpdate
from ..security import current_user, log_activity
from ..services.extractor import engine_capabilities, extract_dimensions_from_file, extract_from_cropped_region
from ..services.tolerance import (
    ISO_2768_ANGULAR_DEFAULT,
    ISO_2768_CHAMFER_RADIUS,
    ISO_2768_LINEAR,
    resolve_dimension_tolerance,
)

router = APIRouter(prefix="/api/drawings", tags=["extraction"])


def _dim_out(d: DrawingDimension) -> DimensionOut:
    out = DimensionOut.model_validate(d)
    if d.verifier:
        out.verified_by_name = d.verifier.full_name or d.verifier.username
    return out


def _recalculate_drawing_metrics(db: Session, drawing: Drawing) -> None:
    dims = db.scalars(
        select(DrawingDimension).where(DrawingDimension.drawing_id == drawing.id)
    ).all()
    if not dims:
        drawing.extraction_accuracy = None
        return

    auto_dims = [d for d in dims if d.source in ("pdf_text", "ocr")]
    if auto_dims:
        clean = sum(1 for d in auto_dims if d.verified and not d.needs_verification)
        verified_any = sum(1 for d in auto_dims if d.verified)
        if verified_any > 0:
            drawing.extraction_accuracy = round((clean / len(auto_dims)) * 100.0, 1)
        else:
            avg_conf = sum(d.confidence for d in auto_dims) / len(auto_dims)
            drawing.extraction_accuracy = round(avg_conf * 100.0, 1)
    else:
        drawing.extraction_accuracy = 100.0

    unverified = any(not d.verified for d in dims)
    if unverified:
        if drawing.status in ("uploaded", "verified"):
            drawing.status = "pending_verification"
    else:
        if drawing.status in ("uploaded", "pending_verification"):
            drawing.status = "verified"


def _renumber_items(db: Session, drawing_id: int) -> None:
    dims = db.scalars(
        select(DrawingDimension)
        .where(DrawingDimension.drawing_id == drawing_id)
        .order_by(DrawingDimension.page_no.asc(), DrawingDimension.item_no.asc(), DrawingDimension.id.asc())
    ).all()
    for idx, dim in enumerate(dims, start=1):
        dim.item_no = idx


@router.get("/extraction/capabilities")
def get_capabilities(_: User = Depends(current_user)):
    return engine_capabilities()


@router.get("/tolerances/iso2768")
def get_iso2768_tables(_: User = Depends(current_user)):
    return {
        "linear": [{"min": lo, "max": hi, "values": vals} for lo, hi, vals in ISO_2768_LINEAR],
        "chamfer_radius": [{"min": lo, "max": hi, "values": vals} for lo, hi, vals in ISO_2768_CHAMFER_RADIUS],
        "angular": ISO_2768_ANGULAR_DEFAULT,
    }


@router.get("/{drawing_id}/dimensions", response_model=list[DimensionOut])
def list_dimensions(drawing_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")
    dims = db.scalars(
        select(DrawingDimension)
        .where(DrawingDimension.drawing_id == drawing_id)
        .order_by(DrawingDimension.item_no.asc(), DrawingDimension.id.asc())
    ).all()
    dirty = False
    for d in dims:
        if not d.tol_source:
            resolve_dimension_tolerance(d, drawing.general_tolerance)
            dirty = True
    if dirty:
        db.commit()
    return [_dim_out(d) for d in dims]


@router.post("/{drawing_id}/extract", response_model=list[DimensionOut])
def run_ai_extraction(
    drawing_id: int,
    replace_existing: bool = Query(default=True),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing or not drawing.file_path:
        raise HTTPException(404, "Drawing not found.")

    path = (UPLOAD_DIR / drawing.file_path).resolve()
    if path.parent != UPLOAD_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "Drawing file missing on disk.")

    try:
        extracted = extract_dimensions_from_file(path)
    except MemoryError:
        gc.collect()
        raise HTTPException(503, "Drawing is too large or high-resolution for current server memory. Try a cropped region or smaller image.")
    except Exception as exc:
        gc.collect()
        raise HTTPException(500, f"AI extraction failed: {exc}")
    finally:
        gc.collect()

    if replace_existing:
        db.execute(delete(DrawingDimension).where(DrawingDimension.drawing_id == drawing.id))
        start_no = 1
    else:
        existing = db.scalars(
            select(DrawingDimension).where(DrawingDimension.drawing_id == drawing.id)
        ).all()
        start_no = len(existing) + 1

    for offset, item in enumerate(extracted):
        dim = DrawingDimension(
            drawing_id=drawing.id,
            item_no=start_no + offset,
            page_no=item.page_no,
            quantity=item.quantity or 1,
            dim_type=item.dim_type,
            raw_text=item.raw_text,
            nominal=item.nominal,
            nominal_text=item.nominal_text,
            unit=item.unit,
            tol_type=item.tol_type,
            upper_tol=item.upper_tol,
            lower_tol=item.lower_tol,
            gdt_symbol=item.gdt_symbol,
            gdt_datum=item.gdt_datum,
            zone_or_note=item.zone_or_note,
            source=item.source,
            confidence=item.confidence,
            needs_verification=item.needs_verification,
            verified=False,
            bbox_x=item.bbox[0] if item.bbox else None,
            bbox_y=item.bbox[1] if item.bbox else None,
            bbox_w=item.bbox[2] if item.bbox else None,
            bbox_h=item.bbox[3] if item.bbox else None,
            balloon_x=item.balloon_x,
            balloon_y=item.balloon_y,
        )
        resolve_dimension_tolerance(dim, drawing.general_tolerance)
        db.add(dim)

    db.flush()
    _recalculate_drawing_metrics(db, drawing)
    drawing.updated_at = utcnow()
    db.commit()

    dims = db.scalars(
        select(DrawingDimension)
        .where(DrawingDimension.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc())
    ).all()
    flagged = sum(1 for d in dims if d.needs_verification)
    log_activity(
        db,
        user,
        "dimensions_extracted",
        f"{drawing.drawing_no or drawing.original_filename}: {len(dims)} extracted & ballooned ({flagged} flagged)",
    )
    return [_dim_out(d) for d in dims]


@router.post("/{drawing_id}/dimensions/crop-ocr", response_model=DimensionOut, status_code=201)
def crop_region_ocr(
    drawing_id: int,
    body: CropOcrRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Run auto-OCR on a manually dragged rectangle on the drawing and add the captured item & balloon."""
    drawing = db.get(Drawing, drawing_id)
    if not drawing or not drawing.file_path:
        raise HTTPException(404, "Drawing not found.")
    path = (UPLOAD_DIR / drawing.file_path).resolve()
    if path.parent != UPLOAD_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "Drawing file missing on disk.")

    item = extract_from_cropped_region(path, page_no=body.page_no, crop_box=(body.x, body.y, body.w, body.h))
    existing_count = len(
        db.scalars(select(DrawingDimension).where(DrawingDimension.drawing_id == drawing.id)).all()
    )

    dim = DrawingDimension(
        drawing_id=drawing.id,
        item_no=existing_count + 1,
        page_no=item.page_no,
        quantity=item.quantity or 1,
        dim_type=item.dim_type,
        raw_text=item.raw_text,
        nominal=item.nominal,
        nominal_text=item.nominal_text,
        unit=item.unit,
        tol_type=item.tol_type,
        upper_tol=item.upper_tol,
        lower_tol=item.lower_tol,
        gdt_symbol=item.gdt_symbol,
        gdt_datum=item.gdt_datum,
        zone_or_note=item.zone_or_note,
        source="ocr",
        confidence=item.confidence,
        needs_verification=False,
        verified=True,
        verified_by=user.id,
        bbox_x=item.bbox[0] if item.bbox else None,
        bbox_y=item.bbox[1] if item.bbox else None,
        bbox_w=item.bbox[2] if item.bbox else None,
        bbox_h=item.bbox[3] if item.bbox else None,
        balloon_x=item.balloon_x,
        balloon_y=item.balloon_y,
    )
    resolve_dimension_tolerance(dim, drawing.general_tolerance)
    db.add(dim)
    db.flush()
    _recalculate_drawing_metrics(db, drawing)
    drawing.updated_at = utcnow()
    db.commit()
    db.refresh(dim)
    log_activity(db, user, "crop_ocr_added", f"{drawing.drawing_no}: balloon #{dim.item_no} '{dim.nominal_text}'")
    return _dim_out(dim)


@router.post("/{drawing_id}/dimensions", response_model=DimensionOut, status_code=201)
def add_manual_dimension(
    drawing_id: int,
    body: DimensionCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")
    if body.dim_type not in DIM_TYPES:
        raise HTTPException(400, f"Invalid dimension type. Choose from: {', '.join(DIM_TYPES)}.")
    if body.tol_type not in TOL_TYPES:
        raise HTTPException(400, f"Invalid tolerance type. Choose from: {', '.join(TOL_TYPES)}.")

    existing_count = len(
        db.scalars(select(DrawingDimension).where(DrawingDimension.drawing_id == drawing.id)).all()
    )
    nom_txt = body.nominal_text.strip() or (str(body.nominal) if body.nominal is not None else "")
    bx = body.balloon_x if body.balloon_x is not None else 0.12
    by = body.balloon_y if body.balloon_y is not None else min(0.92, 0.10 + existing_count * 0.04)

    dim = DrawingDimension(
        drawing_id=drawing.id,
        item_no=existing_count + 1,
        page_no=body.page_no,
        quantity=body.quantity or 1,
        dim_type=body.dim_type,
        raw_text=body.raw_text.strip() or nom_txt,
        nominal=body.nominal,
        nominal_text=nom_txt,
        unit=body.unit.strip() or "mm",
        tol_type=body.tol_type,
        upper_tol=body.upper_tol,
        lower_tol=body.lower_tol,
        gdt_symbol=body.gdt_symbol.strip(),
        gdt_datum=body.gdt_datum.strip(),
        zone_or_note=body.zone_or_note.strip(),
        source="manual",
        confidence=1.0,
        needs_verification=not body.verified,
        verified=body.verified,
        verified_by=user.id if body.verified else None,
        bbox_x=body.bbox_x,
        bbox_y=body.bbox_y,
        bbox_w=body.bbox_w,
        bbox_h=body.bbox_h,
        balloon_x=round(bx, 4),
        balloon_y=round(by, 4),
    )
    resolve_dimension_tolerance(dim, drawing.general_tolerance)
    db.add(dim)
    db.flush()
    _recalculate_drawing_metrics(db, drawing)
    drawing.updated_at = utcnow()
    db.commit()
    db.refresh(dim)
    log_activity(db, user, "dimension_added", f"{drawing.drawing_no}: balloon #{dim.item_no} ({dim.nominal_text})")
    return _dim_out(dim)


@router.patch("/{drawing_id}/dimensions/{dim_id}", response_model=DimensionOut)
def update_dimension(
    drawing_id: int,
    dim_id: int,
    body: DimensionUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    dim = db.get(DrawingDimension, dim_id)
    if not drawing or not dim or dim.drawing_id != drawing.id:
        raise HTTPException(404, "Dimension not found.")

    data = body.model_dump(exclude_unset=True)
    if "dim_type" in data and data["dim_type"] not in DIM_TYPES:
        raise HTTPException(400, "Invalid dimension type.")
    if "tol_type" in data and data["tol_type"] not in TOL_TYPES:
        raise HTTPException(400, "Invalid tolerance type.")

    for k, v in data.items():
        setattr(dim, k, v.strip() if isinstance(v, str) else v)

    if data.get("verified") is True:
        dim.verified_by = user.id
        dim.needs_verification = False
    elif data.get("verified") is False:
        dim.verified_by = None

    resolve_dimension_tolerance(dim, drawing.general_tolerance)
    db.flush()
    _recalculate_drawing_metrics(db, drawing)
    drawing.updated_at = utcnow()
    db.commit()
    db.refresh(dim)
    return _dim_out(dim)


@router.post("/{drawing_id}/tolerances/apply-iso2768", response_model=list[DimensionOut])
def apply_iso2768_to_drawing(
    drawing_id: int,
    general_tolerance: str = Query(default=""),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")

    if general_tolerance.strip():
        drawing.general_tolerance = general_tolerance.strip()[:60]
    elif not drawing.general_tolerance:
        drawing.general_tolerance = "ISO 2768-mK"

    dims = db.scalars(
        select(DrawingDimension)
        .where(DrawingDimension.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc())
    ).all()

    general_updated = 0
    for d in dims:
        if d.tol_type == "general":
            general_updated += 1
        resolve_dimension_tolerance(d, drawing.general_tolerance)

    drawing.updated_at = utcnow()
    db.commit()
    log_activity(
        db,
        user,
        "tolerances_resolved",
        f"{drawing.drawing_no or drawing.original_filename}: applied {drawing.general_tolerance} ({general_updated} general items; explicit/limit preserved)",
    )
    return [_dim_out(d) for d in dims]


@router.post("/{drawing_id}/dimensions/renumber", response_model=list[DimensionOut])
def renumber_balloons(
    drawing_id: int,
    mode: str = Query(default="spatial"),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")

    dims = db.scalars(
        select(DrawingDimension).where(DrawingDimension.drawing_id == drawing.id)
    ).all()

    if mode == "spatial":
        dims.sort(
            key=lambda d: (
                d.page_no,
                round(d.balloon_y if d.balloon_y is not None else (d.bbox_y or 0.5), 2),
                round(d.balloon_x if d.balloon_x is not None else (d.bbox_x or 0.5), 2),
                d.id,
            )
        )
    else:
        dims.sort(key=lambda d: (d.item_no, d.id))

    for idx, d in enumerate(dims, start=1):
        d.item_no = idx

    drawing.status = "ballooned"
    drawing.updated_at = utcnow()
    db.commit()
    log_activity(db, user, "balloons_renumbered", f"{drawing.drawing_no or drawing.original_filename}: {len(dims)} balloons")
    return [_dim_out(d) for d in dims]


@router.post("/{drawing_id}/dimensions/verify-all", response_model=list[DimensionOut])
def verify_all_dimensions(
    drawing_id: int,
    include_flagged: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")

    dims = db.scalars(
        select(DrawingDimension)
        .where(DrawingDimension.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc())
    ).all()

    verified_count = 0
    for d in dims:
        if not d.verified and (include_flagged or not d.needs_verification):
            d.verified = True
            d.needs_verification = False
            d.verified_by = user.id
            verified_count += 1

    _recalculate_drawing_metrics(db, drawing)
    drawing.updated_at = utcnow()
    db.commit()
    log_activity(
        db,
        user,
        "dimensions_verified",
        f"{drawing.drawing_no or drawing.original_filename}: verified {verified_count} items",
    )
    return [_dim_out(d) for d in dims]


@router.delete("/{drawing_id}/dimensions/{dim_id}")
def delete_dimension(
    drawing_id: int,
    dim_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    dim = db.get(DrawingDimension, dim_id)
    if not drawing or not dim or dim.drawing_id != drawing.id:
        raise HTTPException(404, "Dimension not found.")

    label = dim.nominal_text or dim.raw_text
    db.delete(dim)
    db.flush()
    _renumber_items(db, drawing.id)
    _recalculate_drawing_metrics(db, drawing)
    drawing.updated_at = utcnow()
    db.commit()
    log_activity(db, user, "dimension_deleted", f"{drawing.drawing_no}: removed '{label}'")
    return {"ok": True}


from pydantic import BaseModel as _PydanticBaseModel
from typing import List as _List, Optional as _Optional
from PIL import Image as _PILImage, ImageSequence as _ImageSequence, ImageOps as _ImageOps, ImageEnhance as _ImageEnhance
from fastapi import File as _File, UploadFile as _UploadFile
import re as _re
import json as _json

try:
    import pypdfium2 as _pdfium
except Exception:
    _pdfium = None

try:
    import numpy as _np
    from app.services.extractor import _ocr_engine as _shared_ocr
    if _shared_ocr is not None:
        _multi_ocr_engine = _shared_ocr
    else:
        from rapidocr_onnxruntime import RapidOCR as _RapidOCR
        _multi_ocr_engine = _RapidOCR()
except Exception:
    _np = None
    _multi_ocr_engine = None

_CUSTOM_TOL_FILE = UPLOAD_DIR / "_custom_tolerance_rules.json"


class MagicViewOcrRequest(_PydanticBaseModel):
    page_no: int = 1
    x: float
    y: float
    w: float
    h: float
    rotation: int = 0
    is_magic_view: bool = False


class ReorderDimensionsRequest(_PydanticBaseModel):
    ordered_ids: _List[int]


def _load_custom_tol_rules() -> list[dict]:
    if _CUSTOM_TOL_FILE.is_file():
        try:
            return _json.loads(_CUSTOM_TOL_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def _apply_custom_tol_if_matched(dim: DrawingDimension) -> bool:
    if dim.nominal is None:
        return False
    val = abs(float(dim.nominal))
    for r in _load_custom_tol_rules():
        if float(r["min_val"]) <= val <= float(r["max_val"]):
            u = float(r["upr_tol"])
            l = -abs(float(r["lwr_tol"]))
            dim.tol_type = "general"
            dim.tol_source = f"Custom Chart ({r.get('source', 'JPG')})"
            dim.upper_tol = u
            dim.lower_tol = l
            dim.min_limit = round(dim.nominal + l, 4)
            dim.max_limit = round(dim.nominal + u, 4)
            return True
    return False


def _load_page_pil_for_magic(src_path, page_no: int):
    ext = src_path.suffix.lower()
    if ext == ".pdf":
        if _pdfium is None:
            raise HTTPException(status_code=400, detail="pypdfium2 is required to render PDF pages.")
        pdf_doc = _pdfium.PdfDocument(str(src_path))
        try:
            idx = min(max(0, page_no - 1), len(pdf_doc) - 1)
            bmp = pdf_doc[idx].render(scale=1.8)
            return bmp.to_pil().convert("RGB")
        finally:
            pdf_doc.close()
    with _PILImage.open(src_path) as im:
        frames = list(_ImageSequence.Iterator(im))
        idx = min(max(0, page_no - 1), len(frames) - 1)
        return frames[idx].convert("RGB")


def _run_rapid_pass(pil_img):
    res, _ = _multi_ocr_engine(_np.array(pil_img))
    if not res:
        return []
    w, h = pil_img.size
    hits = []
    for box, txt, score in res:
        t = str(txt or "").strip()
        if not t:
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        x0, x1 = max(0.0, min(xs) / max(1, w)), min(1.0, max(xs) / max(1, w))
        y0, y1 = max(0.0, min(ys) / max(1, h)), min(1.0, max(ys) / max(1, h))
        hits.append({
            "text": t,
            "bx": x0,
            "by": y0,
            "bw": max(0.01, x1 - x0),
            "bh": max(0.01, y1 - y0),
            "cx": (x0 + x1) / 2.0,
            "cy": (y0 + y1) / 2.0,
            "conf": float(score) if isinstance(score, (int, float)) else 0.88,
        })
    return hits


def _ocr_single_angle(pil_img):
    if _multi_ocr_engine is None or _np is None:
        return []
    rgb = pil_img.convert("RGB")
    gray = _ImageOps.grayscale(rgb)

    # Pass 1: standard contrast enhancement for CAD drawings
    enh1 = _ImageEnhance.Contrast(gray).enhance(1.5).convert("RGB")
    hits = _run_rapid_pass(enh1)

    # Pass 2: high-contrast + sharpened pass for thin/light/stylized engineering fonts
    if not hits:
        sharp = _ImageEnhance.Sharpness(gray).enhance(2.2)
        enh2 = _ImageEnhance.Contrast(sharp).enhance(2.3).convert("RGB")
        hits = _run_rapid_pass(enh2)

    # Pass 3: binary threshold pass for faint/hollow/stylized fonts
    if not hits:
        arr = _np.array(_ImageOps.autocontrast(gray))
        bw = ((arr < 165).astype(_np.uint8)) * 255
        enh3 = _PILImage.fromarray(bw, mode="L").convert("RGB")
        hits = _run_rapid_pass(enh3)

    # Pass 4: inverted contrast pass for light text/symbols or dark/shaded callouts
    if not hits:
        inv = _ImageOps.invert(_ImageOps.autocontrast(gray)).convert("RGB")
        hits = _run_rapid_pass(inv)

    return hits


def _scan_multi_angle_multi_dim(crop_img, upscale: float = 1.4):
    """Detects ALL dimensions inside a selected box across 0°, 90°, 270°, and 180° orientations."""
    work = crop_img.convert("RGB")
    if upscale > 1.0:
        work = work.resize(
            (max(1, int(work.width * upscale)), max(1, int(work.height * upscale))),
            _PILImage.Resampling.LANCZOS,
        )

    for angle in (0, 90, 270, 180):
        rot = work if angle == 0 else work.rotate(angle, expand=True)
        hits = _ocr_single_angle(rot)
        if not hits:
            continue
        mapped = []
        for h in hits:
            cx, cy = h["cx"], h["cy"]
            bx, by, bw, bh = h["bx"], h["by"], h["bw"], h["bh"]
            if angle == 90:
                cx, cy = 1.0 - h["cy"], h["cx"]
                bx, by = max(0.0, cx - bh / 2.0), max(0.0, cy - bw / 2.0)
                bw, bh = bh, bw
            elif angle == 270:
                cx, cy = h["cy"], 1.0 - h["cx"]
                bx, by = max(0.0, cx - bh / 2.0), max(0.0, cy - bw / 2.0)
                bw, bh = bh, bw
            elif angle == 180:
                cx, cy = 1.0 - h["cx"], 1.0 - h["cy"]
                bx, by = max(0.0, 1.0 - (h["bx"] + h["bw"])), max(0.0, 1.0 - (h["by"] + h["bh"]))
            mapped.append({
                "text": h["text"],
                "cx": cx,
                "cy": cy,
                "bx": bx,
                "by": by,
                "bw": bw,
                "bh": bh,
                "conf": h["conf"],
            })
        mapped.sort(key=lambda item: (round(item["cy"], 2), item["cx"]))
        return mapped
    return []




class UnitConvertRequest(_PydanticBaseModel):
    to_unit: str = "mm"  # "mm" or "in"


class BoxReOcrRequest(_PydanticBaseModel):
    page_no: int = 1
    bbox_x: float
    bbox_y: float
    bbox_w: float
    bbox_h: float
    rotation: int = 0


# Trained symbol catalog for GD&T, diameter, chamfer, and feature callouts
TRAINED_GDT_SYMBOLS = {
    "⌖": ("gdt", "position"),
    "⏥": ("gdt", "flatness"),
    "∥": ("gdt", "parallelism"),
    "⊥": ("gdt", "perpendicularity"),
    "◎": ("gdt", "concentricity"),
    "↗": ("gdt", "runout"),
    "⌭": ("gdt", "profile"),
    "∠": ("angle", "angularity"),
    "⌵": ("linear", "countersink"),
    "⌴": ("linear", "counterbore"),
    "↧": ("linear", "depth"),
}



def _has_hollow_ring_dot_in_strip(gray_arr, y0: int, y1: int, x0: int, x1: int) -> bool:
    """
    Detects an unfilled/ring decimal dot (dark outer ring border with a lighter inner hole/center)
    inside a region strip so ring dots are recognized as decimal points '.' and not dropped.
    """
    if gray_arr is None or y1 <= y0 or x1 <= x0:
        return False
    sub = gray_arr[y0:y1, x0:x1]
    if sub.size < 9:
        return False
    sh, sw = sub.shape
    dark_mask = sub < 145
    dark_frac = float(dark_mask.mean())
    if sh < 4 or sw < 4:
        return 0.015 <= dark_frac <= 0.35
    if not (0.02 <= dark_frac <= 0.45):
        return False
    cy0, cy1 = max(1, sh // 3), max(2, (2 * sh) // 3)
    cx0, cx1 = max(1, sw // 3), max(2, (2 * sw) // 3)
    if cy1 > cy0 and cx1 > cx0:
        center_bright = float((sub[cy0:cy1, cx0:cx1] >= 145).mean())
        if center_bright > 0.25 and dark_frac >= 0.03:
            return True
    return 0.015 <= dark_frac <= 0.25


def _recover_ring_and_fill_dots(crop_img, text: str) -> str:
    """
    Normalizes ring/hollow decimal dots, removes stray dot-only noise glyphs,
    and restores missing decimal points '.' between digits when a hollow/ring dot is present.
    """
    s = (text or "").strip()
    s = _re.sub(r"[·•‧．｡˙,◦◌]", ".", s)
    s = _re.sub(r"(\d)\s*(?:°|º|[oO])\s*(\d)", r"\1.\2", s)
    s = _re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", s)
    s = _re.sub(r"(?<![0-9.])\.(\d+)", r"0.\1", s)
    s = _re.sub(r"(\d+(?:\.\d+)?)\s*(?:°|º|\bDEG\b)", r"\1°", s, flags=_re.I)

    if "." in s:
        return s

    m2 = _re.fullmatch(r"([1-9])([0-9])(°?)", s)
    if m2 and _np is not None:
        gray = _np.array(_ImageOps.grayscale(crop_img.convert("RGB")))
        h, w = gray.shape
        if h > 0 and w > 0:
            y_a, y_b = int(h * 0.35), int(h * 0.92)
            x_a, x_b = int(w * 0.30), int(w * 0.70)
            if _has_hollow_ring_dot_in_strip(gray, y_a, y_b, x_a, x_b):
                return f"{m2.group(1)}.{m2.group(2)}{m2.group(3)}"

    return s


def _normalize_decimal_token(tok: str, crop_img=None) -> str:
    s = _recover_ring_and_fill_dots(crop_img, tok) if crop_img is not None else _re.sub(r"[·•‧．｡˙,◦◌]", ".", (tok or "").strip())
    # If a small square glyph sits right before a decimal number like "□.95" or "口 . 95", keep square prefix & normalize ".95" -> "0.95"
    s = _re.sub(r"([□☐▢⬜口⌫])\s*\.\s*(\d+)", r"\g<1>0.\2", s)
    s = _re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", s)
    s = _re.sub(r"(?<![0-9.])\.(\d+)", r"0.\1", s)
    s = _re.sub(r"(\d+(?:\.\d+)?)\s*(?:°|º|\bDEG\b)", r"\1°", s, flags=_re.I)
    return s


def _classify_feature_difference(raw_text: str, crop_img=None) -> dict:
    """
    Distinguishes between:
    - hollow/ring or small decimal points (., ·, •, ○, ◌)
    - square feature callouts (□, ☐, ▢, 口)
    - diameter callouts (Ø, Φ, ∅)
    - angular dimensions (6.5°, deg)
    - chamfers (0.5x45, 4x45, C1.0)
    """
    normalized = _normalize_decimal_token(raw_text or "", crop_img=crop_img)
    return _parse_detected_token(normalized)


def _parse_detected_token(raw_text: str, default_unit: str = "mm") -> dict:
    cleaned = _normalize_decimal_token(" ".join((raw_text or "").strip().split()))
    quantity = 1
    unit = "in" if ("in" in (default_unit or "").lower() or '"' in cleaned) else "mm"

    # 1. Check quantity x value pattern like "2x10", "2 X 10", "3x6.2"
    qty_match = _re.match(r"^(\d+)\s*[xX×]\s*(.+)$", cleaned)
    working_str = cleaned
    if qty_match:
        q_val = int(qty_match.group(1))
        rest_val = _normalize_decimal_token(qty_match.group(2).strip())
        cham_check = _re.match(
            r"^(?:CHAM(?:FER)?\s*)?(\d+(?:\.\d+)?|\.\d+)\s*[xX×]\s*(\d+(?:\.\d+)?)\s*(?:°|DEG)?$",
            cleaned,
            _re.I,
        )
        if (
            cham_check
            and not _re.search(r"\bCHAM(?:FER)?\b", cleaned, _re.I)
            and float(cham_check.group(2)) in (15.0, 30.0, 45.0, 60.0)
            and float(cham_check.group(1)) <= 20.0
        ):
            c_len_str = _normalize_decimal_token(cham_check.group(1))
            c_ang_str = _normalize_decimal_token(cham_check.group(2)).rstrip("°")
            return {
                "dim_type": "chamfer",
                "quantity": 1,
                "raw_text": cleaned,
                "nominal": float(c_len_str),
                "nominal_text": f"{c_len_str}x{c_ang_str}°",
                "unit": unit,
                "tol_type": "general",
                "upper_tol": None,
                "lower_tol": None,
                "zone_or_note": f"Chamfer {c_len_str} {unit} x {c_ang_str}°",
            }
        quantity = max(1, q_val)
        working_str = rest_val

    # 2. Chamfer patterns: "CHAM 4x45", "4x45", "0.5x45", "0.5 x 45°", "C0.5"
    cham_m = _re.search(
        r"(?:CHAM(?:FER)?\s*)?(\d+(?:\.\d+)?|\.\d+)\s*[xX×]\s*(\d+(?:\.\d+)?)\s*(?:°|DEG)?",
        working_str,
        _re.I,
    )
    if cham_m and (_re.search(r"\bCHAM(?:FER)?\b", working_str, _re.I) or float(cham_m.group(2)) in (15.0, 30.0, 45.0, 60.0)):
        c_len_str = _normalize_decimal_token(cham_m.group(1))
        c_ang_str = _normalize_decimal_token(cham_m.group(2)).rstrip("°")
        return {
            "dim_type": "chamfer",
            "quantity": quantity,
            "raw_text": cleaned,
            "nominal": float(c_len_str),
            "nominal_text": f"{c_len_str}x{c_ang_str}°",
            "unit": unit,
            "tol_type": "general",
            "upper_tol": None,
            "lower_tol": None,
            "zone_or_note": f"Chamfer {c_len_str} {unit} x {c_ang_str}°",
        }

    c_shorthand = _re.match(r"^[Cc]\s*(\d+(?:\.\d+)?|\.\d+)$", working_str)
    if c_shorthand:
        c_len_str = _normalize_decimal_token(c_shorthand.group(1))
        return {
            "dim_type": "chamfer",
            "quantity": quantity,
            "raw_text": cleaned,
            "nominal": float(c_len_str),
            "nominal_text": f"C{c_len_str}",
            "unit": unit,
            "tol_type": "general",
            "upper_tol": None,
            "lower_tol": None,
            "zone_or_note": f"Chamfer C{c_len_str} ({c_len_str}x45°)",
        }

    # 3. Trained Geometric / GD&T / Square / Diameter / Radius / Thread / Angle detection
    square_re = _re.compile(r"[□☐▢⬜口⌫]|\bSQ\b", _re.I)
    dia_re = _re.compile(r"[ØΦøφ∅⍫〇]|\bDIA\b", _re.I)
    has_square_sym = bool(square_re.search(working_str))
    has_dia_sym = bool(dia_re.search(working_str))

    dim_type = "linear"
    for sym, (dtype, _) in TRAINED_GDT_SYMBOLS.items():
        if sym in working_str:
            dim_type = dtype
            break

    ang_m = _re.search(r"(\d+(?:\.\d+)?|\.\d+)\s*°", working_str)
    if ang_m and dim_type == "linear":
        ang_num_str = _normalize_decimal_token(ang_m.group(1))
        return {
            "dim_type": "angle",
            "quantity": quantity,
            "raw_text": cleaned,
            "nominal": float(ang_num_str),
            "nominal_text": f"{ang_num_str}°",
            "unit": "°",
            "tol_type": "general",
            "upper_tol": None,
            "lower_tol": None,
            "zone_or_note": "",
        }

    if dim_type == "linear":
        if has_dia_sym:
            dim_type = "diameter"
        elif _re.search(r"\bR\s*(?:\d+(?:\.\d+)?|\.\d+)", working_str):
            dim_type = "radius"
        elif _re.search(r"\bM\d+", working_str):
            dim_type = "thread"
        elif len(working_str) > 22 and not _re.search(r"\d+(?:\.\d+)?", working_str):
            dim_type = "note"

    upper_tol = None
    lower_tol = None
    tol_type = "general"
    pm = _re.search(r"±\s*(\d+(?:\.\d+)?|\.\d+)", working_str)
    if pm:
        v = float(_normalize_decimal_token(pm.group(1)))
        upper_tol, lower_tol, tol_type = v, -v, "explicit"
    else:
        bi = _re.search(
            r"([+-]\s*(?:\d+(?:\.\d+)?|\.\d+))\s*/\s*([+-]\s*(?:\d+(?:\.\d+)?|\.\d+))",
            working_str,
        )
        if bi:
            upper_tol = abs(float(_normalize_decimal_token(bi.group(1).replace(" ", ""))))
            lower_tol = -abs(float(_normalize_decimal_token(bi.group(2).replace(" ", ""))))
            tol_type = "explicit"

    val_m = _re.search(
        r"([ØΦøφ∅⍫□☐▢⬜口⌫R]?\s*(?:\d+(?:\.\d+)?|\.\d+)(?:°)?|\bM\d+(?:x\d+(?:\.\d+)?)?\b)",
        working_str,
    )
    raw_nom = val_m.group(0).strip() if val_m else working_str
    nom_txt = _normalize_decimal_token(raw_nom)
    if has_dia_sym and not _re.match(r"^[ØΦøφ∅⍫]", nom_txt) and _re.match(r"^\d", nom_txt):
        nom_txt = f"Ø{nom_txt}"
    elif has_square_sym and not _re.match(r"^[□☐▢⬜口⌫]", nom_txt) and _re.match(r"^\d", nom_txt):
        nom_txt = f"□{nom_txt}"

    num_m = _re.search(r"(\d+(?:\.\d+)?)", nom_txt)
    nom_val = float(num_m.group(1)) if num_m else None

    note_str = working_str
    if pm:
        note_str = note_str.replace(pm.group(0), " ")
    if val_m and val_m.group(0) != working_str:
        note_str = note_str.replace(val_m.group(0), " ")
    note_str = _re.sub(r"\s+", " ", note_str).strip(" -/,;")

    return {
        "dim_type": dim_type,
        "quantity": quantity,
        "raw_text": cleaned,
        "nominal": nom_val,
        "nominal_text": nom_txt,
        "unit": "°" if dim_type == "angle" else unit,
        "tol_type": tol_type,
        "upper_tol": upper_tol,
        "lower_tol": lower_tol,
        "zone_or_note": note_str,
    }


@router.post("/{drawing_id}/dimensions/{dim_id}/reocr-box", response_model=DimensionOut)
def reocr_adjusted_dimension_box(
    drawing_id: int,
    dim_id: int,
    payload: BoxReOcrRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Re-runs multi-angle OCR on a user-adjusted dimension border box and updates the dimension value."""
    drawing = db.get(Drawing, drawing_id)
    dim = db.get(DrawingDimension, dim_id)
    if not drawing or not dim or dim.drawing_id != drawing.id:
        raise HTTPException(404, "Dimension not found.")
    if not drawing.file_path:
        raise HTTPException(404, "Drawing file missing.")
    src = (UPLOAD_DIR / drawing.file_path).resolve()
    if not src.is_file():
        raise HTTPException(404, "Drawing file missing on disk.")

    img = _load_page_pil_for_magic(src, payload.page_no)
    if payload.rotation % 360 != 0:
        img = img.rotate(-payload.rotation, expand=True)

    iw, ih = img.size
    left = max(0, min(iw - 1, int(payload.bbox_x * iw)))
    top = max(0, min(ih - 1, int(payload.bbox_y * ih)))
    right = max(left + 1, min(iw, int((payload.bbox_x + payload.bbox_w) * iw)))
    bottom = max(top + 1, min(ih, int((payload.bbox_y + payload.bbox_h) * ih)))
    crop_img = img.crop((left, top, right, bottom))

    hits = _scan_multi_angle_multi_dim(crop_img, upscale=1.8)
    if not hits:
        hits = _scan_multi_angle_multi_dim(crop_img, upscale=1.8)

    dim.bbox_x = round(payload.bbox_x, 4)
    dim.bbox_y = round(payload.bbox_y, 4)
    dim.bbox_w = round(payload.bbox_w, 4)
    dim.bbox_h = round(payload.bbox_h, 4)

    if hits:
        combined = " ".join(h["text"] for h in hits)
        parsed = _parse_detected_token(combined, default_unit=dim.unit or "mm")
        dim.dim_type = parsed["dim_type"]
        dim.quantity = parsed["quantity"]
        dim.raw_text = parsed["raw_text"]
        dim.nominal = parsed["nominal"]
        dim.nominal_text = parsed["nominal_text"]
        dim.unit = parsed["unit"]
        if parsed["upper_tol"] is not None:
            dim.upper_tol = parsed["upper_tol"]
        if parsed["lower_tol"] is not None:
            dim.lower_tol = parsed["lower_tol"]
        if parsed["zone_or_note"]:
            dim.zone_or_note = parsed["zone_or_note"]
        if not _apply_custom_tol_if_matched(dim):
            resolve_dimension_tolerance(dim, drawing.general_tolerance)

    drawing.updated_at = utcnow()
    db.commit()
    db.refresh(dim)
    return _dim_out(dim)


@router.post("/{drawing_id}/dimensions/convert-unit")
def convert_drawing_units(
    drawing_id: int,
    payload: UnitConvertRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")
    target = (payload.to_unit or "mm").lower()
    if target not in ("mm", "in"):
        raise HTTPException(400, "Target unit must be 'mm' or 'in'.")

    dims = db.scalars(
        select(DrawingDimension)
        .where(DrawingDimension.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc(), DrawingDimension.id.asc())
    ).all()

    for d in dims:
        if d.dim_type == "angle" or d.unit == "°":
            continue
        cur_unit = (d.unit or "mm").lower()
        if cur_unit == target:
            continue
        factor = 25.4 if target == "mm" else (1.0 / 25.4)
        decimals = 3 if target == "mm" else 4

        if d.nominal is not None:
            d.nominal = round(float(d.nominal) * factor, decimals)
            prefix = ""
            m_pre = _re.match(r"^([ØΦR]+\s*)", d.nominal_text or "")
            if m_pre:
                prefix = m_pre.group(1)
            d.nominal_text = f"{prefix}{d.nominal:g}"

        if d.upper_tol is not None:
            d.upper_tol = round(float(d.upper_tol) * factor, decimals)
        if d.lower_tol is not None:
            d.lower_tol = round(float(d.lower_tol) * factor, decimals)
        if d.min_limit is not None:
            d.min_limit = round(float(d.min_limit) * factor, decimals)
        if d.max_limit is not None:
            d.max_limit = round(float(d.max_limit) * factor, decimals)
        d.unit = target

    drawing.updated_at = utcnow()
    db.commit()
    updated = db.scalars(
        select(DrawingDimension)
        .where(DrawingDimension.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc(), DrawingDimension.id.asc())
    ).all()
    log_activity(db, user, "units_converted", f"{drawing.drawing_no}: converted to {target}")
    return [_dim_out(d) for d in updated]


@router.post("/{drawing_id}/dimensions/magic-view-ocr")
def magic_view_ocr(
    drawing_id: int,
    payload: MagicViewOcrRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Captures ONE or MULTIPLE dimensions inside the dragged rectangle across any angle (0°, 90°, 270°, 180°)
    and assigns each detected dimension its own sequential balloon number (1..N) and leader arrow.
    """
    drawing = db.get(Drawing, drawing_id)
    if not drawing or not drawing.file_path:
        raise HTTPException(status_code=404, detail="Drawing not found")
    src = (UPLOAD_DIR / drawing.file_path).resolve()
    if not src.is_file():
        raise HTTPException(status_code=404, detail="Drawing file missing on disk")

    try:
        img = _load_page_pil_for_magic(src, payload.page_no)
        if payload.rotation % 360 != 0:
            img = img.rotate(-payload.rotation, expand=True)

        iw, ih = img.size
        left = max(0, min(iw - 1, int(payload.x * iw)))
        top = max(0, min(ih - 1, int(payload.y * ih)))
        right = max(left + 1, min(iw, int((payload.x + payload.w) * iw)))
        bottom = max(top + 1, min(ih, int((payload.y + payload.h) * ih)))
        crop_img = img.crop((left, top, right, bottom))

        hits = _scan_multi_angle_multi_dim(crop_img, upscale=1.6 if payload.is_magic_view else 1.3)
        if not hits:
            hits = _scan_multi_angle_multi_dim(crop_img, upscale=2.0)
        if not hits and payload.is_magic_view:
            hits = _scan_multi_angle_multi_dim(crop_img, upscale=2.4)

        cleaned_hits = []
        skip_next = False
        for i, h in enumerate(hits):
            if skip_next:
                skip_next = False
                continue
            raw_h = _recover_ring_and_fill_dots(crop_img, h.get("text") or "")
            if raw_h in ("", ".", "·", "•", "○", "◦", "◌") and (h.get("bw", 0) * h.get("bh", 0)) < 0.0008:
                if i + 1 < len(hits):
                    nxt = hits[i + 1]
                    nxt_t = _recover_ring_and_fill_dots(crop_img, nxt.get("text") or "")
                    cleaned_hits.append({
                        **nxt,
                        "text": f".{nxt_t}" if not nxt_t.startswith(".") else nxt_t,
                    })
                    skip_next = True
                continue
            cleaned_hits.append({**h, "text": raw_h})
        hits = cleaned_hits

        existing = db.scalars(
            select(DrawingDimension).where(DrawingDimension.drawing_id == drawing.id)
        ).all()
        next_no = max([d.item_no for d in existing], default=0) + 1

        if not payload.is_magic_view and len(hits) > 1:
            combined_txt = " ".join(h["text"] for h in hits)
            min_bx = min(h["bx"] for h in hits)
            min_by = min(h["by"] for h in hits)
            max_bx = max(h["bx"] + h["bw"] for h in hits)
            max_by = max(h["by"] + h["bh"] for h in hits)
            avg_conf = sum(h["conf"] for h in hits) / len(hits)
            hits = [{
                "text": combined_txt,
                "bx": min_bx,
                "by": min_by,
                "bw": max(0.01, max_bx - min_bx),
                "bh": max(0.01, max_by - min_by),
                "conf": avg_conf,
            }]

        default_u = "in" if ("inch" in (drawing.general_tolerance or "").lower() or "in" in (drawing.notes or "").lower()) else "mm"
        created_dims = []
        for idx, hit in enumerate(hits):
            parsed = _parse_detected_token(hit["text"], default_unit=default_u)
            bx = payload.x + hit["bx"] * payload.w
            by = payload.y + hit["by"] * payload.h
            bw = max(0.012, hit["bw"] * payload.w)
            bh = max(0.012, hit["bh"] * payload.h)
            bal_x = min(0.96, max(0.03, bx + bw + 0.048))
            bal_y = min(0.96, max(0.03, by - 0.014 + (idx % 3) * 0.014))

            dim = DrawingDimension(
                drawing_id=drawing.id,
                item_no=next_no + idx,
                page_no=payload.page_no,
                quantity=parsed["quantity"],
                dim_type=parsed["dim_type"],
                raw_text=parsed["raw_text"],
                nominal=parsed["nominal"],
                nominal_text=parsed["nominal_text"],
                unit="°" if parsed["dim_type"] == "angle" else "mm",
                tol_type=parsed["tol_type"],
                upper_tol=parsed["upper_tol"],
                lower_tol=parsed["lower_tol"],
                gdt_symbol="",
                gdt_datum="",
                zone_or_note=parsed["zone_or_note"],
                source="ocr",
                confidence=hit["conf"],
                needs_verification=True,
                verified=False,
                bbox_x=round(bx, 4),
                bbox_y=round(by, 4),
                bbox_w=round(bw, 4),
                bbox_h=round(bh, 4),
                balloon_x=round(bal_x, 4),
                balloon_y=round(bal_y, 4),
            )
            if not _apply_custom_tol_if_matched(dim):
                resolve_dimension_tolerance(dim, drawing.general_tolerance)
            db.add(dim)
            created_dims.append(dim)

        db.commit()
        _recalculate_drawing_metrics(db, drawing)
        db.commit()
        for d in created_dims:
            db.refresh(d)
        return [_dim_out(d) for d in created_dims]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Multi-dimension OCR error: {exc}")


@router.post("/{drawing_id}/dimensions/reorder")
def reorder_dimensions(
    drawing_id: int,
    payload: ReorderDimensionsRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(status_code=404, detail="Drawing not found")
    all_dims = db.scalars(
        select(DrawingDimension).where(DrawingDimension.drawing_id == drawing.id)
    ).all()
    by_id = {d.id: d for d in all_dims}
    seq = 1
    for did in payload.ordered_ids:
        if did in by_id:
            by_id[did].item_no = seq
            seq += 1
    for d in all_dims:
        if d.id not in payload.ordered_ids:
            d.item_no = seq
            seq += 1
    db.commit()
    updated = db.scalars(
        select(DrawingDimension)
        .where(DrawingDimension.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc(), DrawingDimension.id.asc())
    ).all()
    return [_dim_out(d) for d in updated]


@router.post("/tolerances/upload-jpg")
async def upload_tolerance_jpg(
    file: _UploadFile = _File(...),
    _: User = Depends(current_user),
):
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Uploaded tolerance image is empty.")
    import io as _io
    img = _PILImage.open(_io.BytesIO(raw)).convert("RGB")
    hits = _scan_multi_angle_multi_dim(img, upscale=2.5)
    raw_text = " ".join(str(h.get("text", "")) for h in hits if h.get("text"))
    clean_text = (
        raw_text.replace("??", "?")
        .replace("+/-", "?")
        .replace("+/-", "?")
        .replace("???", "-")
        .replace("???", "-")
        .replace("?", "-")
        .replace("?", "-")
    )

    rules = []
    seen = set()

    # Pattern A: inline min - max ? tol (e.g., 0.5 - 6 ?0.05 or 10 to 30 +/- 0.1)
    for m in re.finditer(
        r"(\d+(?:\.\d+)?)\s*(?:-|to|~)\s*(\d+(?:\.\d+)?)\s*(?:?|\+/-)\s*(\d+(?:\.\d+)?)",
        clean_text,
        re.I,
    ):
        lo, hi, tol = float(m.group(1)), float(m.group(2)), float(m.group(3))
        if hi >= lo and tol > 0:
            key = (lo, hi, tol)
            if key not in seen:
                seen.add(key)
                rules.append({
                    "min_val": lo,
                    "max_val": hi,
                    "upr_tol": tol,
                    "lwr_tol": tol,
                    "source": file.filename or "Tolerance JPG",
                })

    # Pattern B: table-style pairs of ranges (a - b) and tolerances (?x) in same OCR text
    if not rules:
        ranges = []
        for rm in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:-|to|~)\s*(\d+(?:\.\d+)?)", clean_text, re.I):
            lo, hi = float(rm.group(1)), float(rm.group(2))
            if hi > lo:
                ranges.append((lo, hi))
        tols = [float(tm.group(1)) for tm in re.finditer(r"(?:?|\+/-)\s*(\d+(?:\.\d+)?)", clean_text, re.I)]
        for idx, (lo, hi) in enumerate(ranges):
            tol = tols[idx] if idx < len(tols) else (tols[-1] if tols else 0.1)
            key = (lo, hi, tol)
            if key not in seen:
                seen.add(key)
                rules.append({
                    "min_val": lo,
                    "max_val": hi,
                    "upr_tol": tol,
                    "lwr_tol": tol,
                    "source": file.filename or "Tolerance JPG",
                })

    if rules:
        _CUSTOM_TOL_FILE.write_text(_json.dumps(rules, indent=2), encoding="utf-8")

    return {
        "ok": True,
        "ocr_text": clean_text[:600],
        "rules": rules,
    }


@router.post("/{drawing_id}/tolerances/apply-custom")
def apply_custom_tolerance_jpg(
    drawing_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found")
    dims = db.scalars(
        select(DrawingDimension)
        .where(DrawingDimension.drawing_id == drawing.id)
        .order_by(DrawingDimension.item_no.asc())
    ).all()
    for d in dims:
        if not _apply_custom_tol_if_matched(d):
            resolve_dimension_tolerance(d, drawing.general_tolerance or "ISO 2768-mK")
    db.commit()
    return [_dim_out(d) for d in dims]


class TitleBlockOcrRequest(_PydanticBaseModel):
    page_no: int = 1
    x: float = 0.48
    y: float = 0.65
    w: float = 0.52
    h: float = 0.35


def _parse_title_block_fields(lines: list[str]) -> dict:
    joined = " | ".join(lines)
    out = {}

    # Drawing Number
    m_dwg = _re.search(r"(?:DWG|DRAWING)\s*(?:NO|#|NUMBER)?\s*[:.\-]?\s*([A-Z0-9][A-Z0-9_\-/]{2,24})", joined, _re.I)
    if m_dwg:
        out["drawing_no"] = m_dwg.group(1).strip()

    # Revision
    m_rev = _re.search(r"(?:REV|REVISION)\s*[:.\-]?\s*([A-Z0-9]{1,8})", joined, _re.I)
    if m_rev:
        out["revision"] = m_rev.group(1).strip().upper()

    # Part Number
    m_pno = _re.search(r"(?:PART\s*(?:NO|#|NUMBER)|P/N|ITEM\s*CODE)\s*[:.\-]?\s*([A-Z0-9][A-Z0-9_\-/]{1,28})", joined, _re.I)
    if m_pno:
        out["part_no"] = m_pno.group(1).strip()

    # Part Name / Description
    m_pname = _re.search(r"(?:PART\s*NAME|DESCRIPTION|TITLE|COMPONENT)\s*[:.\-]?\s*([A-Z0-9][A-Z0-9\s_\-/]{2,45})", joined, _re.I)
    if m_pname:
        out["part_name"] = m_pname.group(1).split("|")[0].strip()

    # Material
    m_mat = _re.search(r"(?:MATERIAL|MATL|MATERAIL)\s*[:.\-]?\s*([A-Z0-9][A-Z0-9\s_\-/.]{1,40})", joined, _re.I)
    if m_mat:
        out["material"] = m_mat.group(1).split("|")[0].strip()

    # General Tolerance
    m_tol = _re.search(r"(ISO\s*2768[\-\s]*[A-Z]{1,3}|±\s*\d+(?:\.\d+)?)", joined, _re.I)
    if m_tol:
        out["general_tolerance"] = m_tol.group(1).strip()

    # Customer
    m_cust = _re.search(r"(?:CUSTOMER|CLIENT)\s*[:.\-]?\s*([A-Z0-9][A-Z0-9\s&.,\-]{2,40})", joined, _re.I)
    if m_cust:
        out["customer"] = m_cust.group(1).split("|")[0].strip()

    return out


@router.post("/{drawing_id}/title-block-ocr")
def extract_title_block_metadata(
    drawing_id: int,
    payload: TitleBlockOcrRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Captures the bottom-right Title Block table on the drawing via OCR and auto-populates
    Part Name, Part Number, Revision, Drawing No, Material, Customer, and General Tolerance.
    """
    drawing = db.get(Drawing, drawing_id)
    if not drawing or not drawing.file_path:
        raise HTTPException(404, "Drawing not found")
    src = (UPLOAD_DIR / drawing.file_path).resolve()
    if not src.is_file():
        raise HTTPException(404, "Drawing file missing on disk")

    img = _load_page_pil_for_magic(src, payload.page_no)
    iw, ih = img.size
    left = max(0, min(iw - 1, int(payload.x * iw)))
    top = max(0, min(ih - 1, int(payload.y * ih)))
    right = max(left + 1, min(iw, int((payload.x + payload.w) * iw)))
    bottom = max(top + 1, min(ih, int((payload.y + payload.h) * ih)))
    crop_img = img.crop((left, top, right, bottom))

    hits = _scan_multi_angle_multi_dim(crop_img, upscale=1.8)
    if not hits:
        hits = _scan_multi_angle_multi_dim(crop_img, upscale=2.0)

    lines = [h["text"] for h in hits if h.get("text")]
    parsed = _parse_title_block_fields(lines)

    for field in ("drawing_no", "revision", "part_no", "part_name", "material", "customer", "general_tolerance"):
        if parsed.get(field):
            setattr(drawing, field, parsed[field][:80])

    drawing.updated_at = utcnow()
    db.commit()
    db.refresh(drawing)
    log_activity(db, user, "title_block_ocr", f"{drawing.drawing_no}: captured title block metadata")
    return {
        "ok": True,
        "parsed": parsed,
        "raw_lines": lines,
        "drawing": {
            "id": drawing.id,
            "drawing_no": drawing.drawing_no,
            "revision": drawing.revision,
            "part_no": drawing.part_no,
            "part_name": drawing.part_name,
            "material": drawing.material,
            "customer": drawing.customer,
            "general_tolerance": drawing.general_tolerance,
        },
    }
