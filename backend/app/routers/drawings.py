import gc
import io
import re
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageSequence
from pypdf import PdfReader
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

try:
    import pypdfium2 as pdfium
except Exception:
    pdfium = None

from ..config import ALLOWED_EXTENSIONS, MAX_UPLOAD_MB, UPLOAD_DIR
from ..database import get_db
from ..models import DRAWING_STATUSES, Drawing, User, utcnow
from ..schemas import DrawingOut, DrawingUpdate
from ..security import current_user, log_activity, require_admin
from ..services.tolerance import resolve_dimension_tolerance

router = APIRouter(prefix="/api/drawings", tags=["drawings"])

MIME_MAP = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}


def to_drawing_out(d: Drawing) -> DrawingOut:
    out = DrawingOut.model_validate(d)
    if d.creator:
        out.created_by_name = d.creator.full_name or d.creator.username
    if d.revision_approver:
        out.revision_approved_by_name = d.revision_approver.full_name or d.revision_approver.username
    dims = d.dimensions or []
    out.dimension_count = len(dims)
    out.unverified_count = sum(1 for x in dims if not x.verified)
    return out


def _guess_metadata_from_filename(filename: str) -> tuple[str, str]:
    stem = Path(filename).stem.strip()
    rev = ""
    m = re.search(r"(?:[_\-\s](?:rev|r)[_\-\s.]*)([A-Za-z0-9]+)$", stem, re.IGNORECASE)
    if m:
        rev = m.group(1).upper()
        stem = stem[: m.start()].strip(" _-")
    return stem[:80], rev[:20]


def _inspect_file(path: Path, ext: str) -> int:
    if ext == ".pdf":
        reader = PdfReader(str(path))
        return max(1, len(reader.pages))
    with Image.open(path) as img:
        frames = getattr(img, "n_frames", 1)
        return max(1, int(frames))


@router.get("", response_model=list[DrawingOut])
def list_drawings(
    q: str = Query(default="", max_length=120),
    status: str = Query(default="", max_length=40),
    customer: str = Query(default="", max_length=120),
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    stmt = select(Drawing).order_by(Drawing.updated_at.desc(), Drawing.id.desc())
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Drawing.drawing_no.ilike(like),
                Drawing.part_no.ilike(like),
                Drawing.part_name.ilike(like),
                Drawing.customer.ilike(like),
                Drawing.material.ilike(like),
                Drawing.original_filename.ilike(like),
            )
        )
    if status.strip():
        stmt = stmt.where(Drawing.status == status.strip())
    if customer.strip():
        stmt = stmt.where(Drawing.customer.ilike(f"%{customer.strip()}%"))
    rows = db.scalars(stmt).all()
    return [to_drawing_out(r) for r in rows]


@router.post("/upload", response_model=DrawingOut, status_code=201)
async def upload_drawing(
    file: UploadFile = File(...),
    drawing_no: str = Form(default=""),
    part_no: str = Form(default=""),
    part_name: str = Form(default=""),
    revision: str = Form(default=""),
    customer: str = Form(default=""),
    material: str = Form(default=""),
    thickness: str = Form(default=""),
    general_tolerance: str = Form(default=""),
    notes: str = Form(default=""),
    revision_of_id: Optional[int] = Form(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    orig_name = Path(file.filename or "drawing").name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, "Unsupported file type. Upload PDF, JPG, PNG, or TIFF.")

    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Uploaded file is empty.")
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"File exceeds {MAX_UPLOAD_MB} MB limit.")

    parent = None
    if revision_of_id is not None:
        parent = db.get(Drawing, revision_of_id)
        if not parent:
            raise HTTPException(404, "Parent drawing for revision was not found.")

    stored_name = f"{uuid.uuid4().hex}{ext}"
    target = UPLOAD_DIR / stored_name
    target.write_bytes(raw)

    try:
        pages = _inspect_file(target, ext)
    except Exception:
        target.unlink(missing_ok=True)
        raise HTTPException(400, "Could not read drawing file. Ensure it is a valid, unencrypted PDF or image.")

    guessed_no, guessed_rev = _guess_metadata_from_filename(orig_name)
    final_drawing_no = (drawing_no.strip() or (parent.drawing_no if parent else "") or guessed_no)[:80]
    final_revision = (revision.strip() or guessed_rev or ("B" if parent else "0"))[:20]

    drawing = Drawing(
        drawing_no=final_drawing_no,
        part_no=(part_no.strip() or (parent.part_no if parent else ""))[:80],
        part_name=(part_name.strip() or (parent.part_name if parent else ""))[:160],
        revision=final_revision,
        customer=(customer.strip() or (parent.customer if parent else ""))[:160],
        material=(material.strip() or (parent.material if parent else ""))[:120],
        thickness=(thickness.strip() or (parent.thickness if parent else ""))[:40],
        general_tolerance=(general_tolerance.strip() or (parent.general_tolerance if parent else ""))[:60],
        notes=notes.strip(),
        status="uploaded",
        file_path=stored_name,
        original_filename=orig_name[:260],
        mime_type=MIME_MAP.get(ext, file.content_type or "application/octet-stream"),
        file_size_bytes=len(raw),
        page_count=pages,
        revision_of_id=parent.id if parent else None,
        revision_approved=False,
        created_by=user.id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(drawing)
    db.commit()
    db.refresh(drawing)

    label = f"{drawing.drawing_no or orig_name} (Rev {drawing.revision})"
    action = "revision_uploaded" if parent else "drawing_uploaded"
    log_activity(db, user, action, f"Uploaded {label}")
    return to_drawing_out(drawing)


@router.get("/{drawing_id}", response_model=DrawingOut)
def get_drawing(drawing_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")
    return to_drawing_out(drawing)


@router.patch("/{drawing_id}", response_model=DrawingOut)
def update_drawing(
    drawing_id: int,
    body: DrawingUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")

    data = body.model_dump(exclude_unset=True)
    if "status" in data and data["status"] not in DRAWING_STATUSES:
        raise HTTPException(400, f"Invalid status. Choose one of: {', '.join(DRAWING_STATUSES)}.")
    if "revision_of_id" in data and data["revision_of_id"] is not None:
        if data["revision_of_id"] == drawing.id:
            raise HTTPException(400, "A drawing cannot be a revision of itself.")
        if not db.get(Drawing, data["revision_of_id"]):
            raise HTTPException(404, "Parent drawing not found.")

    for k, v in data.items():
        setattr(drawing, k, v.strip() if isinstance(v, str) else v)

    if "general_tolerance" in data:
        for dim in drawing.dimensions or []:
            resolve_dimension_tolerance(dim, drawing.general_tolerance)

    drawing.updated_at = utcnow()
    db.commit()
    db.refresh(drawing)

    verb = "drawing_verified" if data.get("status") == "verified" else "drawing_updated"
    log_activity(db, user, verb, f"{drawing.drawing_no or drawing.original_filename} (Rev {drawing.revision})")
    return to_drawing_out(drawing)


@router.delete("/{drawing_id}")
def delete_drawing(
    drawing_id: int,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    dim_count = len(db.scalars(select(DrawingDimension).where(DrawingDimension.drawing_id == drawing_id)).all())
    if not force and dim_count > 0:
        raise HTTPException(
            409,
            f"Drawing has {dim_count} captured balloons/dimensions. Finish inspection or pass force=true to delete permanently.",
        )
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")
    return to_drawing_out(drawing)


@router.patch("/{drawing_id}", response_model=DrawingOut)
def update_drawing(
    drawing_id: int,
    body: DrawingUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")

    data = body.model_dump(exclude_unset=True)
    if "status" in data and data["status"] not in DRAWING_STATUSES:
        raise HTTPException(400, f"Invalid status. Choose one of: {', '.join(DRAWING_STATUSES)}.")
    if "revision_of_id" in data and data["revision_of_id"] is not None:
        if data["revision_of_id"] == drawing.id:
            raise HTTPException(400, "A drawing cannot be a revision of itself.")
        if not db.get(Drawing, data["revision_of_id"]):
            raise HTTPException(404, "Parent drawing not found.")

    for k, v in data.items():
        setattr(drawing, k, v.strip() if isinstance(v, str) else v)

    if "general_tolerance" in data:
        for dim in drawing.dimensions or []:
            resolve_dimension_tolerance(dim, drawing.general_tolerance)

    drawing.updated_at = utcnow()
    db.commit()
    db.refresh(drawing)

    verb = "drawing_verified" if data.get("status") == "verified" else "drawing_updated"
    log_activity(db, user, verb, f"{drawing.drawing_no or drawing.original_filename} (Rev {drawing.revision})")
    return to_drawing_out(drawing)


@router.delete("/{drawing_id}")
def delete_drawing(drawing_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin),
    force: bool = Query(default=False),
):
    dim_count = len(db.scalars(select(DrawingDimension).where(DrawingDimension.drawing_id == drawing_id)).all())
    if not force and dim_count > 0:
        raise HTTPException(
            409,
            f"Drawing has {dim_count} captured balloons/dimensions. Finish inspection or pass force=true to delete permanently.",
        )
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")
    children = db.scalars(select(Drawing).where(Drawing.revision_of_id == drawing.id)).all()
    for ch in children:
        ch.revision_of_id = drawing.revision_of_id

    label = f"{drawing.drawing_no or drawing.original_filename} (Rev {drawing.revision})"
    stored = drawing.file_path
    db.delete(drawing)
    db.commit()

    if stored:
        target = (UPLOAD_DIR / stored).resolve()
        if target.parent == UPLOAD_DIR.resolve() and target.is_file():
            target.unlink(missing_ok=True)

    log_activity(db, admin, "drawing_deleted", f"Deleted {label}")
    return {"ok": True}


@router.get("/{drawing_id}/revisions", response_model=list[DrawingOut])
def drawing_revisions(drawing_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    drawing = db.get(Drawing, drawing_id)
    if not drawing:
        raise HTTPException(404, "Drawing not found.")

    root = drawing
    seen = {root.id}
    while root.revision_of_id and root.revision_of_id not in seen:
        parent = db.get(Drawing, root.revision_of_id)
        if not parent:
            break
        seen.add(parent.id)
        root = parent

    all_rows = db.scalars(select(Drawing).order_by(Drawing.created_at.asc(), Drawing.id.asc())).all()
    by_parent: dict[int, list[Drawing]] = {}
    for r in all_rows:
        if r.revision_of_id:
            by_parent.setdefault(r.revision_of_id, []).append(r)

    chain: list[Drawing] = []
    visited: set[int] = set()

    def walk(node: Drawing):
        if node.id in visited:
            return
        visited.add(node.id)
        chain.append(node)
        for child in by_parent.get(node.id, []):
            walk(child)

    walk(root)
    if drawing.drawing_no:
        for r in all_rows:
            if r.id not in visited and r.drawing_no.strip().lower() == drawing.drawing_no.strip().lower():
                visited.add(r.id)
                chain.append(r)

    chain.sort(key=lambda x: (x.created_at, x.id))
    return [to_drawing_out(r) for r in chain]


@router.get("/{drawing_id}/file")
def download_drawing_file(
    drawing_id: int,
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing or not drawing.file_path:
        raise HTTPException(404, "Drawing file not found.")
    path = (UPLOAD_DIR / drawing.file_path).resolve()
    if path.parent != UPLOAD_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "Drawing file missing on disk.")
    disposition = "attachment" if download else "inline"
    return FileResponse(
        path,
        media_type=drawing.mime_type or "application/octet-stream",
        filename=drawing.original_filename or path.name,
        content_disposition_type=disposition,
    )


@router.get("/{drawing_id}/preview")
def preview_drawing_page(
    drawing_id: int,
    page: int = Query(default=1, ge=1),
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    drawing = db.get(Drawing, drawing_id)
    if not drawing or not drawing.file_path:
        raise HTTPException(404, "Drawing file not found.")
    path = (UPLOAD_DIR / drawing.file_path).resolve()
    if path.parent != UPLOAD_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "Drawing file missing on disk.")

    ext = path.suffix.lower()
    if ext == ".pdf":
        if pdfium is None:
            raise HTTPException(500, "pypdfium2 is required to render PDF pages.")
        pdf_doc = pdfium.PdfDocument(str(path))
        try:
            idx = min(max(0, page - 1), len(pdf_doc) - 1)
            bitmap = pdf_doc[idx].render(scale=1.5)
            pil_img = bitmap.to_pil().convert("RGB")
            buf = io.BytesIO()
            pil_img.save(buf, format="PNG")
            return Response(content=buf.getvalue(), media_type="image/png")
        finally:
            try:
                pdf_doc.close()
            finally:
                gc.collect()

    if ext in {".tif", ".tiff"}:
        with Image.open(path) as img:
            frames = list(ImageSequence.Iterator(img))
            idx = min(max(0, page - 1), len(frames) - 1)
            frame = frames[idx].convert("RGB")
            buf = io.BytesIO()
            frame.save(buf, format="PNG")
            return Response(content=buf.getvalue(), media_type="image/png")

    return FileResponse(
        path,
        media_type=drawing.mime_type or "application/octet-stream",
        filename=drawing.original_filename or path.name,
        content_disposition_type="inline",
    )


@router.post("/{drawing_id}/rotate")
def rotate_drawing_permanent(
    drawing_id: int,
    angle: int = Query(default=90),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Permanently rotate the drawing image on disk by 90/180/270 deg and transform all balloon/bbox coordinates."""
    drawing = db.get(Drawing, drawing_id)
    if not drawing or not drawing.file_path:
        raise HTTPException(404, "Drawing not found.")
    path = (UPLOAD_DIR / drawing.file_path).resolve()
    if not path.is_file():
        raise HTTPException(404, "Drawing file missing on disk.")

    step = angle % 360
    if step == 0:
        return to_drawing_out(drawing)

    ext = path.suffix.lower()
    if ext == ".pdf":
        if pdfium is None:
            raise HTTPException(400, "pypdfium2 is required to rotate PDFs.")
        pdf_doc = pdfium.PdfDocument(str(path))
        try:
            bmp = pdf_doc[0].render(scale=1.6)
            pil_img = bmp.to_pil().convert("RGB")
        finally:
            pdf_doc.close()
        rot_img = pil_img.rotate(-step, expand=True)
        new_name = f"{uuid.uuid4().hex}.png"
        new_path = UPLOAD_DIR / new_name
        rot_img.save(new_path, format="PNG")
        path.unlink(missing_ok=True)
        drawing.file_path = new_name
        drawing.mime_type = "image/png"
        drawing.page_count = 1
    else:
        with Image.open(path) as im:
            rot_img = im.convert("RGB").rotate(-step, expand=True)
        rot_img.save(path)

    def rot_pt(x: float, y: float, deg: int) -> tuple[float, float]:
        if deg == 90:
            return round(1.0 - y, 4), round(x, 4)
        if deg == 180:
            return round(1.0 - x, 4), round(1.0 - y, 4)
        if deg == 270:
            return round(y, 4), round(1.0 - x, 4)
        return x, y

    for d in drawing.dimensions or []:
        if d.balloon_x is not None and d.balloon_y is not None:
            d.balloon_x, d.balloon_y = rot_pt(d.balloon_x, d.balloon_y, step)
        if d.bbox_x is not None and d.bbox_y is not None:
            bw = d.bbox_w or 0.02
            bh = d.bbox_h or 0.02
            cx = d.bbox_x + bw / 2.0
            cy = d.bbox_y + bh / 2.0
            ncx, ncy = rot_pt(cx, cy, step)
            nw = bh if step in (90, 270) else bw
            nh = bw if step in (90, 270) else bh
            d.bbox_x = round(max(0.0, ncx - nw / 2.0), 4)
            d.bbox_y = round(max(0.0, ncy - nh / 2.0), 4)
            d.bbox_w = round(nw, 4)
            d.bbox_h = round(nh, 4)

    drawing.updated_at = utcnow()
    db.commit()
    db.refresh(drawing)
    log_activity(db, user, "drawing_rotated", f"{drawing.drawing_no}: rotated {step} deg")
    return to_drawing_out(drawing)
