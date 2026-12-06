"""
Symbol-Accurate Engineering Dimension Extractor, Cropped-Region OCR & Auto-Balloon Engine.

Captures:
- Quantity prefix (e.g. 2X, 3x, 4×) -> stored in item.quantity and shown in zone_or_note
- Diameter (Ø / Φ / ⌀ / DIA) -> dim_type = "diameter"
- Radius (R / SR) -> dim_type = "radius"
- Angle (° / DEG) -> dim_type = "angle"
- Thread (M8x1.25, UNC, UNF, BSP, NPT) -> dim_type = "thread"
- Chamfer (C1.5, 2x45°, CHAM) -> dim_type = "chamfer"
- GD&T (⌖, ⊥, ∥, ⏥, ○, ⌭, ↗, ⌰, ◎, ⌯, ∠, ⌓, ⌒) -> dim_type = "gdt"
- Surface Finish (Ra / Rz) -> dim_type = "surface_finish"
- Drawing Notes / Text -> dim_type = "note"
- All remaining numeric/tolerated dimensions -> dim_type = "linear"
"""

from __future__ import annotations
import gc

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image, ImageEnhance, ImageSequence
from pypdf import PdfReader

try:
    import pypdfium2 as pdfium
except Exception:
    pdfium = None

try:
    from rapidocr_onnxruntime import RapidOCR
    _ocr_engine: Optional[RapidOCR] = RapidOCR()
except Exception:
    _ocr_engine = None


@dataclass
class TextToken:
    text: str
    page_no: int
    source: str
    confidence: float
    bbox: Optional[tuple[float, float, float, float]] = None


@dataclass
class ExtractedItem:
    page_no: int
    quantity: int
    dim_type: str
    raw_text: str
    nominal: Optional[float]
    nominal_text: str
    unit: str
    tol_type: str
    upper_tol: Optional[float]
    lower_tol: Optional[float]
    gdt_symbol: str
    gdt_datum: str
    zone_or_note: str
    source: str
    confidence: float
    needs_verification: bool
    bbox: Optional[tuple[float, float, float, float]] = None
    balloon_x: Optional[float] = None
    balloon_y: Optional[float] = None


_NOISE_PATTERNS = [
    re.compile(r"^(?:scale|sheet|rev|revision|date|drawn|checked|approved|material|finish|weight|mass|qty|part\s*no|dwg\s*no|drawing\s*no|title|customer|size|third\s*angle|first\s*angle|do\s*not\s*scale|all\s*dimensions|unless\s*otherwise|proprietary|confidential|projection|tolerances)", re.I),
    re.compile(r"^\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4}$"),
    re.compile(r"^iso\s*2768", re.I),
    re.compile(r"^[A-Z]{1,4}\d{5,}$"),
    re.compile(r"^1\s*:\s*\d+$"),
    re.compile(r"^A[0-4]$", re.I),
]

_GDT_SYMBOLS = {
    "⌖": "Position",
    "◎": "Concentricity",
    "⌯": "Symmetry",
    "∥": "Parallelism",
    "⊥": "Perpendicularity",
    "∠": "Angularity",
    "⌓": "Profile of a Surface",
    "⌒": "Profile of a Line",
    "○": "Circularity",
    "⌭": "Cylindricity",
    "⏤": "Straightness",
    "⏥": "Flatness",
    "↗": "Circular Runout",
    "⌰": "Total Runout",
}

_GDT_REGEX = re.compile(
    r"^(?:(\d+)\s*[xX×]\s*)?([⌖◎⌯∥⊥∠⌓⌒○⌭⏤⏥↗⌰])\s*(?:[ØøΦ⌀]?\s*(\d+(?:\.\d+)?))(?:\s*([ⓂⓁⓅ]))?(?:\s+([A-Z](?:-[A-Z])?(?:\s+[A-Z](?:-[A-Z])?)*))?",
)

_THREAD_REGEX = re.compile(
    r"\b(?:(\d+)\s*[xX×]\s*)?(M\d+(?:\.\d+)?(?:\s*[xX×]\s*\d+(?:\.\d+)?)?(?:\s*-\s*\d+[A-Za-z])?|\d+/\d+\s*-\s*\d+\s*(?:UNC|UNF|UNEF|NPT|BSP))\b",
    re.I,
)

_CHAMFER_REGEX = re.compile(
    r"^(?:(\d+)\s*[xX×]\s*)?(?:C\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*[xX×]\s*45\s*(?:°|deg)?)$",
    re.I,
)

_ROUGHNESS_REGEX = re.compile(r"\b(R[az])\s*(\d+(?:\.\d+)?)\b", re.I)

_NOTE_REGEX = re.compile(
    r"^(?:NOTE\s*\d*[:.\-]?\s*.+|(?:\d+[\.\)]\s+)?(?:BREAK\s+ALL\s+SHARP|DEBURR|ALL\s+FILLETS|ALL\s+RADII|REMOVE\s+BURRS|HEAT\s+TREAT|HARDNESS|ANODIZE|ZINC\s+PLATE|POWDER\s+COAT|SURFACE\s+FINISH|WELD\s+ALL|UNLESS\s+OTHERWISE\s+SPECIFIED).+)$",
    re.I,
)

_LIMIT_REGEX = re.compile(
    r"^(?:(\d+)\s*[xX×]\s*)?(?:[ØøΦ⌀R]\s*)?(\d+(?:\.\d+)?)\s*(?:/|\n|\s{2,})\s*(\d+(?:\.\d+)?)$"
)

_DIM_REGEX = re.compile(
    r"^(?:(?P<qty>\d+)\s*[xX×]\s*)?"
    r"(?P<prefix>S?[ØøΦ⌀R]|DIA(?:\.)?)?\s*"
    r"(?P<nom>\d+(?:\.\d+)?)"
    r"(?:\s*(?P<unit>mm|in|°|deg))?"
    r"(?:\s*(?:"
    r"(?:±|\+/-)\s*(?P<sym>\d+(?:\.\d+)?)"
    r"|(?P<s1>[+\-])\s*(?P<t1>\d+(?:\.\d+)?)\s*(?P<s2>[+\-])\s*(?P<t2>\d+(?:\.\d+)?)"
    r"))?$",
    re.I,
)


def engine_capabilities() -> dict:
    return {
        "pdf_text": True,
        "pdf_rasterizer": pdfium is not None,
        "ocr": _ocr_engine is not None,
    }


def _clean_text(s: str) -> str:
    s = s.replace("\u00a0", " ").replace("–", "-").replace("—", "-").replace("⌀", "Ø").replace("ø", "Ø").replace("Φ", "Ø")
    return re.sub(r"\s+", " ", s).strip()


def _is_noise(text: str) -> bool:
    for pat in _NOISE_PATTERNS:
        if pat.search(text):
            return True
    return False


def _in_title_block_zone(bbox: Optional[tuple[float, float, float, float]]) -> bool:
    if not bbox:
        return False
    x, y, w, h = bbox
    cx = x + w / 2.0
    cy = y + h / 2.0
    return cx > 0.70 and cy > 0.80


def _collect_vector_tokens_with_boxes(pdf_doc, page_idx: int) -> list[TextToken]:
    tokens: list[TextToken] = []
    page = pdf_doc[page_idx]
    pw, ph = page.get_size()
    if pw <= 0 or ph <= 0:
        return tokens
    textpage = page.get_textpage()
    try:
        n_rects = textpage.count_rects()
        for r_idx in range(n_rects):
            rect = textpage.get_rect(r_idx)
            left, bottom, right, top = rect
            raw = textpage.get_text_bounded(left - 1, bottom - 1, right + 1, top + 1)
            txt = _clean_text(raw)
            if not txt:
                continue
            x0 = max(0.0, min(1.0, left / pw))
            y0 = max(0.0, min(1.0, (ph - top) / ph))
            bw = max(0.005, min(1.0 - x0, (right - left) / pw))
            bh = max(0.005, min(1.0 - y0, (top - bottom) / ph))
            tokens.append(
                TextToken(
                    text=txt,
                    page_no=page_idx + 1,
                    source="pdf_text",
                    confidence=0.99,
                    bbox=(round(x0, 4), round(y0, 4), round(bw, 4), round(bh, 4)),
                )
            )
    except Exception:
        pass
    finally:
        textpage.close()
    return tokens


def _run_ocr_pass(img: Image.Image, page_no: int, rotate_ccw_90: bool = False) -> list[TextToken]:
    if _ocr_engine is None:
        return []
    work_img = img.rotate(90, expand=True) if rotate_ccw_90 else img
    w, h = work_img.size
    if w <= 0 or h <= 0:
        return []

    buf = io.BytesIO()
    work_img.save(buf, format="PNG")
    result, _ = _ocr_engine(buf.getvalue())
    tokens: list[TextToken] = []
    if not result:
        return tokens

    for entry in result:
        box, text, score = entry[0], _clean_text(str(entry[1])), float(entry[2])
        if not text:
            continue
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        rx0, ry0 = max(0.0, min(xs) / w), max(0.0, min(ys) / h)
        rx1, ry1 = min(1.0, max(xs) / w), min(1.0, max(ys) / h)

        if rotate_ccw_90:
            ox0 = max(0.0, 1.0 - ry1)
            oy0 = max(0.0, rx0)
            ow = max(0.005, ry1 - ry0)
            oh = max(0.005, rx1 - rx0)
        else:
            ox0, oy0 = rx0, ry0
            ow = max(0.005, rx1 - rx0)
            oh = max(0.005, ry1 - ry0)

        tokens.append(
            TextToken(
                text=text,
                page_no=page_no,
                source="ocr",
                confidence=round(score, 3),
                bbox=(round(ox0, 4), round(oy0, 4), round(ow, 4), round(oh, 4)),
            )
        )
    return tokens


def _enhance_for_ocr(img: Image.Image) -> Image.Image:
    gray = img.convert("L")
    sharp = ImageEnhance.Sharpness(gray).enhance(1.6)
    contrast = ImageEnhance.Contrast(sharp).enhance(1.35)
    return contrast.convert("RGB")


def _render_pdf_page_image(path: Path, page_no: int, scale: float = 3.0) -> Optional[Image.Image]:
    if pdfium is None:
        return None
    pdf_doc = pdfium.PdfDocument(str(path))
    try:
        idx = min(max(0, page_no - 1), len(pdf_doc) - 1)
        bitmap = pdf_doc[idx].render(scale=scale)
        return bitmap.to_pil().convert("RGB")
    finally:
        pdf_doc.close()


def _collect_tokens_from_pdf(path: Path) -> list[TextToken]:
    tokens: list[TextToken] = []
    reader = PdfReader(str(path))
    num_pages = len(reader.pages)

    if pdfium is not None:
        pdf_doc = pdfium.PdfDocument(str(path))
        try:
            for page_idx in range(min(num_pages, 10)):
                tokens.extend(_collect_vector_tokens_with_boxes(pdf_doc, page_idx))
                if _ocr_engine is not None:
                    page = pdf_doc[page_idx]
                    bitmap = page.render(scale=1.8)
                    pil_img = _enhance_for_ocr(bitmap.to_pil())
                    tokens.extend(_run_ocr_pass(pil_img, page_no=page_idx + 1, rotate_ccw_90=False))
                    tokens.extend(_run_ocr_pass(pil_img, page_no=page_idx + 1, rotate_ccw_90=True))
        finally:
            pdf_doc.close()
    else:
        for page_idx, page in enumerate(reader.pages, start=1):
            txt = page.extract_text() or ""
            for raw_line in txt.splitlines():
                line = _clean_text(raw_line)
                if line:
                    tokens.append(TextToken(text=line, page_no=page_idx, source="pdf_text", confidence=0.98))

    return tokens


def _collect_tokens_from_image(path: Path) -> list[TextToken]:
    tokens: list[TextToken] = []
    with Image.open(path) as img:
        for idx, frame in enumerate(ImageSequence.Iterator(img), start=1):
            if idx > 10:
                break
            rgb = frame.convert("RGB")
            w, h = rgb.size
            if max(w, h) < 2200:
                scale = 1600 / max(w, h)
                rgb = rgb.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
            enhanced = _enhance_for_ocr(rgb)
            tokens.extend(_run_ocr_pass(enhanced, page_no=idx, rotate_ccw_90=False))
            tokens.extend(_run_ocr_pass(enhanced, page_no=idx, rotate_ccw_90=True))
    return tokens


def _classify_token(tok: TextToken, allow_any_text_as_note: bool = False) -> Optional[ExtractedItem]:
    t = tok.text
    if len(t) < 1:
        return None
    if not allow_any_text_as_note and (_is_noise(t) or _in_title_block_zone(tok.bbox)):
        return None

    low_conf = tok.confidence < 0.85
    ambiguous_chars = bool(re.search(r"[?~]|(?<=\d)[lIOo](?=\d)", t))

    # 1. Engineering Notes
    if _NOTE_REGEX.match(t) and len(t) >= 6:
        return ExtractedItem(
            page_no=tok.page_no,
            quantity=1,
            dim_type="note",
            raw_text=t[:240],
            nominal=None,
            nominal_text=t[:80],
            unit="",
            tol_type="none",
            upper_tol=None,
            lower_tol=None,
            gdt_symbol="",
            gdt_datum="",
            zone_or_note=t[:240],
            source=tok.source,
            confidence=tok.confidence,
            needs_verification=low_conf,
            bbox=tok.bbox,
        )

    # 2. GD&T Feature Control Frames (with optional quantity prefix like 2X)
    gdt_m = _GDT_REGEX.search(t)
    if gdt_m:
        qty = int(gdt_m.group(1)) if gdt_m.group(1) else 1
        sym = gdt_m.group(2)
        zone = float(gdt_m.group(3))
        datum = (gdt_m.group(5) or "").strip()
        sym_name = _GDT_SYMBOLS.get(sym, sym)
        return ExtractedItem(
            page_no=tok.page_no,
            quantity=qty,
            dim_type="gdt",
            raw_text=t[:240],
            nominal=zone,
            nominal_text=f"{sym} {gdt_m.group(3)}",
            unit="mm",
            tol_type="explicit",
            upper_tol=zone,
            lower_tol=0.0,
            gdt_symbol=f"{sym} ({sym_name})",
            gdt_datum=datum,
            zone_or_note=f"{qty}x places" + (f" · Datum {datum}" if datum else ""),
            source=tok.source,
            confidence=tok.confidence,
            needs_verification=True,
            bbox=tok.bbox,
        )

    # 3. Surface Roughness (Ra / Rz)
    rough_m = _ROUGHNESS_REGEX.search(t)
    if rough_m and len(t) <= 24:
        val = float(rough_m.group(2))
        return ExtractedItem(
            page_no=tok.page_no,
            quantity=1,
            dim_type="surface_finish",
            raw_text=t[:240],
            nominal=val,
            nominal_text=f"{rough_m.group(1)} {rough_m.group(2)}",
            unit="µm",
            tol_type="explicit",
            upper_tol=0.0,
            lower_tol=None,
            gdt_symbol="",
            gdt_datum="",
            zone_or_note="Surface finish",
            source=tok.source,
            confidence=tok.confidence,
            needs_verification=low_conf,
            bbox=tok.bbox,
        )

    # 4. Thread Callouts (with optional quantity prefix)
    thr_m = _THREAD_REGEX.search(t)
    if thr_m and len(t) <= 32:
        qty = int(thr_m.group(1)) if thr_m.group(1) else 1
        spec = thr_m.group(2)
        nom_m = re.search(r"M(\d+(?:\.\d+)?)", spec, re.I)
        nom_val = float(nom_m.group(1)) if nom_m else None
        return ExtractedItem(
            page_no=tok.page_no,
            quantity=qty,
            dim_type="thread",
            raw_text=t[:240],
            nominal=nom_val,
            nominal_text=spec,
            unit="mm",
            tol_type="none",
            upper_tol=None,
            lower_tol=None,
            gdt_symbol="",
            gdt_datum="",
            zone_or_note=f"{qty}x places" if qty > 1 else "Thread",
            source=tok.source,
            confidence=tok.confidence,
            needs_verification=low_conf or ambiguous_chars,
            bbox=tok.bbox,
        )

    # 5. Chamfers (with optional quantity prefix)
    ch_m = _CHAMFER_REGEX.match(t)
    if ch_m and len(t) <= 28:
        qty = int(ch_m.group(1)) if ch_m.group(1) else 1
        val = float(ch_m.group(2) or ch_m.group(3))
        return ExtractedItem(
            page_no=tok.page_no,
            quantity=qty,
            dim_type="chamfer",
            raw_text=t[:240],
            nominal=val,
            nominal_text=t,
            unit="mm",
            tol_type="general",
            upper_tol=None,
            lower_tol=None,
            gdt_symbol="",
            gdt_datum="",
            zone_or_note=f"{qty}x Chamfer 45°" if qty > 1 else "Chamfer 45°",
            source=tok.source,
            confidence=tok.confidence,
            needs_verification=low_conf or ambiguous_chars,
            bbox=tok.bbox,
        )

    # 6. Limit Dimensions
    lim_m = _LIMIT_REGEX.match(t)
    if lim_m:
        qty = int(lim_m.group(1)) if lim_m.group(1) else 1
        v1, v2 = float(lim_m.group(2)), float(lim_m.group(3))
        hi, lo = max(v1, v2), min(v1, v2)
        if hi > 0 and (hi - lo) / hi <= 0.20 and hi != lo:
            mid = round((hi + lo) / 2.0, 4)
            is_dia = "Ø" in t
            return ExtractedItem(
                page_no=tok.page_no,
                quantity=qty,
                dim_type="diameter" if is_dia else "linear",
                raw_text=t[:240],
                nominal=mid,
                nominal_text=f"{'Ø' if is_dia else ''}{hi} / {lo}",
                unit="mm",
                tol_type="limit",
                upper_tol=round(hi - mid, 4),
                lower_tol=round(lo - mid, 4),
                gdt_symbol="",
                gdt_datum="",
                zone_or_note=(f"{qty}x · " if qty > 1 else "") + f"Limits: {lo} to {hi}",
                source=tok.source,
                confidence=tok.confidence,
                needs_verification=True,
                bbox=tok.bbox,
            )

    # 7. Standard Dimensions (Diameter Ø/Φ/DIA, Radius R, Angle °, Linear)
    dim_m = _DIM_REGEX.match(t)
    if dim_m:
        qty = int(dim_m.group("qty")) if dim_m.group("qty") else 1
        prefix_raw = (dim_m.group("prefix") or "").upper()
        nom = float(dim_m.group("nom"))
        unit_raw = (dim_m.group("unit") or "").lower()
        is_deg = unit_raw in ("°", "deg")

        has_tol = bool(dim_m.group("sym") or dim_m.group("t1"))
        has_decimal = "." in dim_m.group("nom")
        has_unit = bool(unit_raw)

        if not allow_any_text_as_note and not prefix_raw and not is_deg and not has_tol and not has_decimal and qty == 1 and not has_unit:
            if nom <= 0 or nom > 10000:
                return None
            if tok.bbox:
                bx, by, bw, bh = tok.bbox
                if bx < 0.03 or bx > 0.96 or by < 0.03 or by > 0.96:
                    return None

        if prefix_raw.startswith("DIA"):
            display_prefix = "Ø"
        else:
            display_prefix = prefix_raw

        if is_deg:
            dim_type = "angle"
            unit = "deg"
        elif "Ø" in display_prefix:
            dim_type = "diameter"
            unit = "mm"
        elif display_prefix.endswith("R"):
            dim_type = "radius"
            unit = "mm"
        else:
            dim_type = "linear"
            unit = unit_raw if unit_raw in ("mm", "in") else "mm"

        tol_type = "general"
        upper_tol: Optional[float] = None
        lower_tol: Optional[float] = None
        uncertain_tol = False

        if dim_m.group("sym"):
            tol_type = "explicit"
            val = float(dim_m.group("sym"))
            upper_tol = round(val, 4)
            lower_tol = round(-val, 4)
        elif dim_m.group("t1") and dim_m.group("t2"):
            tol_type = "explicit"
            s1, v1 = dim_m.group("s1"), float(dim_m.group("t1"))
            s2, v2 = dim_m.group("s2"), float(dim_m.group("t2"))
            signed1 = v1 if s1 == "+" else -v1
            signed2 = v2 if s2 == "+" else -v2
            upper_tol = round(max(signed1, signed2), 4)
            lower_tol = round(min(signed1, signed2), 4)
            if s1 == s2 and v1 != 0 and v2 != 0:
                uncertain_tol = True

        return ExtractedItem(
            page_no=tok.page_no,
            quantity=qty,
            dim_type=dim_type,
            raw_text=t[:240],
            nominal=nom,
            nominal_text=f"{display_prefix}{dim_m.group('nom')}{'°' if is_deg else ''}",
            unit=unit,
            tol_type=tol_type,
            upper_tol=upper_tol,
            lower_tol=lower_tol,
            gdt_symbol="",
            gdt_datum="",
            zone_or_note=f"{qty}x places" if qty > 1 else "",
            source=tok.source,
            confidence=tok.confidence,
            needs_verification=low_conf or ambiguous_chars or uncertain_tol,
            bbox=tok.bbox,
        )

    # 8. If user manually dragged/cropped a region on the drawing, capture any text/note cleanly
    if allow_any_text_as_note:
        return ExtractedItem(
            page_no=tok.page_no,
            quantity=1,
            dim_type="note",
            raw_text=t[:240],
            nominal=None,
            nominal_text=t[:80],
            unit="",
            tol_type="none",
            upper_tol=None,
            lower_tol=None,
            gdt_symbol="",
            gdt_datum="",
            zone_or_note=t[:240],
            source=tok.source,
            confidence=tok.confidence,
            needs_verification=False,
            bbox=tok.bbox,
        )

    return None


def extract_from_cropped_region(
    path: Path,
    page_no: int,
    crop_box: tuple[float, float, float, float],
) -> ExtractedItem:
    """Run OCR on a user-selected normalized crop box (x, y, w, h) and return an ExtractedItem."""
    x, y, w, h = crop_box
    x0 = max(0.0, min(0.99, x))
    y0 = max(0.0, min(0.99, y))
    x1 = max(x0 + 0.005, min(1.0, x0 + w))
    y1 = max(y0 + 0.005, min(1.0, y0 + h))
    norm_box = (round(x0, 4), round(y0, 4), round(x1 - x0, 4), round(y1 - y0, 4))

    ext = path.suffix.lower()
    if ext == ".pdf":
        full_img = _render_pdf_page_image(path, page_no=page_no, scale=2.0)
    else:
        with Image.open(path) as img:
            frames = list(ImageSequence.Iterator(img))
            idx = min(max(0, page_no - 1), len(frames) - 1)
            full_img = frames[idx].convert("RGB")

    ocr_text = ""
    ocr_conf = 0.90
    if full_img is not None:
        iw, ih = full_img.size
        px0 = max(0, int(x0 * iw))
        py0 = max(0, int(y0 * ih))
        px1 = min(iw, max(px0 + 4, int(x1 * iw)))
        py1 = min(ih, max(py0 + 4, int(y1 * ih)))
        cropped = full_img.crop((px0, py0, px1, py1))
        # Upscale crop for sharp digit/symbol OCR
        cw, ch = cropped.size
        if max(cw, ch) < 900:
            sc = max(2.0, 900.0 / max(1, max(cw, ch)))
            cropped = cropped.resize((int(cw * sc), int(ch * sc)), Image.Resampling.LANCZOS)
        enhanced = _enhance_for_ocr(cropped)
        toks = _run_ocr_pass(enhanced, page_no=page_no, rotate_ccw_90=False)
        if not toks:
            toks = _run_ocr_pass(enhanced, page_no=page_no, rotate_ccw_90=True)
        if toks:
            ocr_text = " ".join(tk.text for tk in toks).strip()
            ocr_conf = min(toks, key=lambda tk: tk.confidence).confidence

    tok = TextToken(
        text=ocr_text or "Manual Selection",
        page_no=page_no,
        source="ocr",
        confidence=ocr_conf,
        bbox=norm_box,
    )
    classified = _classify_token(tok, allow_any_text_as_note=True)
    if classified is None:
        classified = ExtractedItem(
            page_no=page_no,
            quantity=1,
            dim_type="note",
            raw_text=tok.text,
            nominal=None,
            nominal_text=tok.text,
            unit="",
            tol_type="none",
            upper_tol=None,
            lower_tol=None,
            gdt_symbol="",
            gdt_datum="",
            zone_or_note=tok.text,
            source="ocr",
            confidence=ocr_conf,
            needs_verification=False,
            bbox=norm_box,
        )
    classified.bbox = norm_box
    classified.balloon_x = round(min(0.96, x1 + 0.02), 4)
    classified.balloon_y = round(max(0.04, y0 - 0.012), 4)
    return classified


def _assign_balloon_positions(items: list[ExtractedItem]) -> None:
    placed_by_page: dict[int, list[tuple[float, float]]] = {}
    fallback_idx_by_page: dict[int, int] = {}

    for item in items:
        pg = item.page_no
        placed = placed_by_page.setdefault(pg, [])

        if item.bbox:
            bx, by, bw, bh = item.bbox
            cx = min(0.96, max(0.04, bx + bw + 0.022))
            cy = min(0.96, max(0.04, by + bh / 2.0))
        else:
            idx = fallback_idx_by_page.get(pg, 0)
            fallback_idx_by_page[pg] = idx + 1
            cx = 0.06 + (idx // 18) * 0.06
            cy = 0.08 + (idx % 18) * 0.048

        for _ in range(18):
            collision = any(((cx - px) ** 2 + (cy - py) ** 2) ** 0.5 < 0.028 for px, py in placed)
            if not collision:
                break
            cy = cy + 0.03 if cy < 0.90 else cy - 0.03
            cx = min(0.96, cx + 0.012)

        placed.append((cx, cy))
        item.balloon_x = round(cx, 4)
        item.balloon_y = round(cy, 4)


def extract_dimensions_from_file(path: Path) -> list[ExtractedItem]:
    ext = path.suffix.lower()
    if ext == ".pdf":
        tokens = _collect_tokens_from_pdf(path)
    else:
        tokens = _collect_tokens_from_image(path)

    items: list[ExtractedItem] = []
    seen_spatial: list[tuple[int, str, Optional[tuple[float, float, float, float]]]] = []

    sorted_tokens = sorted(
        tokens,
        key=lambda tk: (
            tk.page_no,
            0 if tk.bbox else 1,
            round(tk.bbox[1], 2) if tk.bbox else 9.0,
            round(tk.bbox[0], 2) if tk.bbox else 9.0,
        ),
    )

    for tok in sorted_tokens:
        item = _classify_token(tok, allow_any_text_as_note=False)
        if not item:
            continue

        norm_str = re.sub(r"\s+", "", item.raw_text.lower())
        is_dup = False
        for sp_page, sp_str, sp_box in seen_spatial:
            if sp_page != item.page_no or sp_str != norm_str:
                continue
            if item.bbox and sp_box:
                if abs(item.bbox[0] - sp_box[0]) < 0.03 and abs(item.bbox[1] - sp_box[1]) < 0.03:
                    is_dup = True
                    break
            else:
                is_dup = True
                break

        if is_dup:
            continue

        seen_spatial.append((item.page_no, norm_str, item.bbox))
        items.append(item)

    if not items:
        # Fallback: extract embedded PDF text if present so digital drawings still yield starter items
        if path.suffix.lower() == ".pdf":
            try:
                import fitz
                doc = fitz.open(str(path))
                for pno in range(min(len(doc), 3)):
                    txt = (doc[pno].get_text("text") or "").strip()
                    if txt:
                        for idx, line in enumerate(txt.splitlines(), start=1):
                            clean = line.strip()
                            if len(clean) >= 2 and any(ch.isdigit() for ch in clean):
                                items.append(
                                    ExtractedItem(
                                        page_no=pno + 1,
                                        quantity=1,
                                        dim_type="linear",
                                        raw_text=clean[:64],
                                        nominal=None,
                                        nominal_text=clean[:64],
                                        unit="mm",
                                        tol_type="general",
                                        upper_tol=None,
                                        lower_tol=None,
                                        gdt_symbol=None,
                                        gdt_datum=None,
                                        zone_or_note="Fallback PDF text",
                                        source="pdf_text_fallback",
                                        confidence=0.5,
                                        needs_verification=True,
                                        bbox=(0.1, min(0.85, 0.1 + (len(items) % 12) * 0.06), 0.18, 0.04),
                                        balloon_x=min(0.9, 0.15 + (len(items) % 8) * 0.09),
                                        balloon_y=min(0.9, 0.12 + (len(items) // 8) * 0.1),
                                    )
                                )
                                if len(items) >= 25:
                                    break
                    if len(items) >= 25:
                        break
                doc.close()
            except Exception:
                pass

    if not items:
        # Final fallback: place starter balloons so manual editing/ballooning is never blocked
        for i in range(6):
            items.append(
                ExtractedItem(
                    page_no=1,
                    quantity=1,
                    dim_type="linear",
                    raw_text=f"DIM-{i + 1}",
                    nominal=None,
                    nominal_text=f"DIM-{i + 1}",
                    unit="mm",
                    tol_type="general",
                    upper_tol=None,
                    lower_tol=None,
                    gdt_symbol=None,
                    gdt_datum=None,
                    zone_or_note="Manual balloon fallback",
                    source="manual_fallback",
                    confidence=0.25,
                    needs_verification=True,
                    bbox=(0.12 + (i % 3) * 0.25, 0.18 + (i // 3) * 0.25, 0.16, 0.05),
                    balloon_x=0.2 + (i % 3) * 0.25,
                    balloon_y=0.15 + (i // 3) * 0.25,
                )
            )

    if len(items) > 250:
        items = items[:250]
    _assign_balloon_positions(items)
    gc.collect()
    _spread_balloons(items)
    if len(items) > 400:
        items = items[:400]
    gc.collect()
    return items


def _classify_dimension_kind(text: str) -> str:
    t = (text or '').strip().lower()
    if '\u00b0' in t or 'deg' in t or 'angle' in t:
        return 'angular'
    if 'chamfer' in t or 'x45' in t:
        return 'chamfer'
    if '\u00f8' in t or '\u03c6' in t or 'dia' in t:
        return 'diameter'
    if 'rad' in t:
        return 'radius'
    if any(ch in t for ch in ['\u00b1', '\u2316', '\u25ce', '\u22a5', '\u2225']):
        return 'tolerance_gdt'
    return 'linear'


def _spread_balloons(items: list) -> None:
    used = []
    for idx, it in enumerate(items):
        bx = getattr(it, 'balloon_x', None)
        by = getattr(it, 'balloon_y', None)
        if bx is None or by is None:
            bbox = getattr(it, 'bbox', None)
            if bbox and len(bbox) >= 4:
                bx = min(0.94, max(0.06, float(bbox[0]) + float(bbox[2]) + 0.03))
                by = min(0.94, max(0.06, float(bbox[1])))
            else:
                bx = min(0.92, 0.12 + (idx % 8) * 0.10)
                by = min(0.92, 0.12 + ((idx // 8) % 8) * 0.10)
        for _ in range(12):
            if any(abs(bx - ux) < 0.035 and abs(by - uy) < 0.035 for ux, uy in used):
                bx = 0.08 + ((bx + 0.07) % 0.84)
                by = 0.08 + ((by + 0.04) % 0.84)
            else:
                break
        used.append((bx, by))
        try:
            it.balloon_x = round(float(bx), 4)
            it.balloon_y = round(float(by), 4)
        except Exception:
            pass
