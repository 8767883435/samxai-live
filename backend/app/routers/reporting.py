"""
Engineering Report Generators & Sahney Kirkwood Default Dimensional Report Template Populator.
"""

from __future__ import annotations

import io
from copy import copy
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from PIL import Image, ImageDraw, ImageFont, ImageSequence
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

try:
    import pypdfium2 as pdfium
except Exception:
    pdfium = None

from ..models import Drawing, InspectionPlanItem

DEFAULT_TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "templates" / "default_report_template.xlsx"


def _render_drawing_pages_with_balloons(drawing: Drawing, file_path: Path) -> list[Image.Image]:
    ext = file_path.suffix.lower()
    raw_pages: list[Image.Image] = []

    if ext == ".pdf":
        if pdfium is None:
            raise RuntimeError("pypdfium2 is required to render PDF drawings.")
        pdf_doc = pdfium.PdfDocument(str(file_path))
        try:
            for idx in range(len(pdf_doc)):
                bmp = pdf_doc[idx].render(scale=1.6)
                raw_pages.append(bmp.to_pil().convert("RGB"))
        finally:
            pdf_doc.close()
    else:
        with Image.open(file_path) as img:
            for frame in ImageSequence.Iterator(img):
                raw_pages.append(frame.convert("RGB"))

    if not raw_pages:
        return []

    dims = drawing.dimensions or []
    result_pages: list[Image.Image] = []

    for page_idx, page_img in enumerate(raw_pages, start=1):
        canvas_img = page_img.copy()
        draw = ImageDraw.Draw(canvas_img)
        w, h = canvas_img.size
        base_scale = max(w, h) / 1400.0
        radius = max(14, int(((drawing.balloon_size or 26) * 0.55) * base_scale))
        stroke = max(2, int(2.4 * base_scale))
        font_size = max(12, int(radius * 0.95))

        try:
            font = ImageFont.truetype("arial.ttf", font_size)
        except Exception:
            try:
                font = ImageFont.truetype("DejaVuSans-Bold.ttf", font_size)
            except Exception:
                font = ImageFont.load_default()

        for d in dims:
            if d.page_no != page_idx or d.balloon_x is None or d.balloon_y is None:
                continue
            cx = int(d.balloon_x * w)
            cy = int(d.balloon_y * h)
            color = (47, 125, 91) if d.verified else (201, 58, 40)

            if d.bbox_x is not None and d.bbox_y is not None:
                rx0 = int(d.bbox_x * w)
                ry0 = int(d.bbox_y * h)
                rx1 = int((d.bbox_x + (d.bbox_w or 0.03)) * w)
                ry1 = int((d.bbox_y + (d.bbox_h or 0.02)) * h)
                draw.rectangle([rx0, ry0, rx1, ry1], outline=color, width=stroke)
                anchor_x = rx1 if cx >= rx1 else (rx0 if cx <= rx0 else (rx0 + rx1) // 2)
                anchor_y = (ry0 + ry1) // 2
                draw.line([anchor_x, anchor_y, cx, cy], fill=color, width=max(1, stroke - 1))

            draw.ellipse(
                [cx - radius, cy - radius, cx + radius, cy + radius],
                outline=color,
                width=stroke,
            )
            label = str(d.item_no)
            bbox = draw.textbbox((0, 0), label, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            draw.text((cx - tw / 2, cy - th / 2 - bbox[1]), label, fill=color, font=font)

        result_pages.append(canvas_img)

    return result_pages


def build_ballooned_drawing_pdf(drawing: Drawing, file_path: Path) -> bytes:
    pages = _render_drawing_pages_with_balloons(drawing, file_path)
    buf = io.BytesIO()
    c = canvas.Canvas(buf)

    for idx, pil_page in enumerate(pages, start=1):
        pw, ph = pil_page.size
        page_w, page_h = landscape(A4)
        c.setPageSize((page_w, page_h))

        margin = 10 * mm
        footer_h = 12 * mm
        avail_w = page_w - 2 * margin
        avail_h = page_h - 2 * margin - footer_h

        scale = min(avail_w / pw, avail_h / ph)
        draw_w = pw * scale
        draw_h = ph * scale
        x0 = margin + (avail_w - draw_w) / 2
        y0 = margin + footer_h + (avail_h - draw_h) / 2

        img_buf = io.BytesIO()
        pil_page.save(img_buf, format="PNG")
        img_buf.seek(0)
        c.drawImage(ImageReader(img_buf), x0, y0, width=draw_w, height=draw_h)

        c.setStrokeColor(colors.HexColor("#1B2A35"))
        c.setLineWidth(0.8)
        c.rect(margin, margin, avail_w, 9 * mm)
        c.setFont("Helvetica-Bold", 8.5)
        c.setFillColor(colors.HexColor("#1B2A35"))
        c.drawString(
            margin + 4 * mm,
            margin + 3 * mm,
            f"Q-LENS AI BALLOONED DRAWING  |  DWG: {drawing.drawing_no or 'N/A'}  |  REV: {drawing.revision or '0'}  |  PART: {drawing.part_no or 'N/A'}  |  CUSTOMER: {drawing.customer or 'N/A'}  |  PAGE {idx}/{len(pages)}",
        )
        c.showPage()

    c.save()
    return buf.getvalue()


def _copy_row_style(ws, src_row: int, dst_row: int, max_col: int = 11) -> None:
    ws.row_dimensions[dst_row].height = ws.row_dimensions[src_row].height or 15.75
    for col in range(1, max_col + 1):
        sc = ws.cell(src_row, col)
        dc = ws.cell(dst_row, col)
        if sc.has_style:
            dc.font = copy(sc.font)
            dc.fill = copy(sc.fill)
            dc.border = copy(sc.border)
            dc.alignment = copy(sc.alignment)
            dc.number_format = sc.number_format


def _build_sahney_format_excel(
    drawing: Drawing,
    plan_items: Optional[list[InspectionPlanItem]] = None,
    template_path: Optional[Path] = None,
) -> bytes:
    """
    Populates the company Dimensional Report Excel format (`FORMAT.xlsx` -> `Pre6 ballon & report`):
    - Header metadata: Date (B3), Customer (B4), Po no (B5), Inv no (B6), Material (B7), DWG # (B9)
    - Table headers at Row 11:
      Col A: Sr no
      Col B: Type
      Col C: Spec
      Col D: Upr Tol.
      Col E: Lwr Tol.
      Col F: USL (=C{r}+D{r})
      Col G: LSL (=C{r}-E{r})
      Col H: Measured
    - Keeps footer row (`FMT-QA-35 REV 02` and `Checked by: AJAY`) cleanly positioned below all data rows.
    """
    tpl = template_path if (template_path and template_path.is_file()) else DEFAULT_TEMPLATE_PATH
    if not tpl.is_file():
        return _build_fallback_excel(drawing, plan_items or [])

    wb = load_workbook(str(tpl))
    ws = wb["Pre6 ballon & report"] if "Pre6 ballon & report" in wb.sheetnames else wb.active

    # Populate top metadata cells (B3..B9)
    ws["B3"] = datetime.now(timezone.utc).strftime("%d-%m-%Y")
    ws["B4"] = drawing.customer or ""
    ws["B5"] = ""
    ws["B6"] = ""
    ws["B7"] = drawing.material or ""
    part_info = " / ".join(filter(None, [drawing.part_no, drawing.part_name]))
    if part_info:
        ws["E7"] = "Part:"
        ws["F7"] = part_info
    dwg_label = f"{drawing.drawing_no or ''}" + (f" REV {drawing.revision}" if drawing.revision else "")
    ws["B9"] = dwg_label.strip()

    # Build unified row entries from inspection plan items or raw dimensions
    entries = []
    if plan_items:
        for idx, item in enumerate(plan_items, start=1):
            d = item.dimension
            entries.append({
                "sr_no": d.item_no if d else idx,
                "dim_type": d.dim_type if d else "",
                "spec": d.nominal if (d and d.nominal is not None) else ((d.nominal_text or d.raw_text) if d else ""),
                "is_numeric": bool(d and d.nominal is not None),
                "upr_tol": d.upper_tol if (d and d.upper_tol is not None) else (0.0 if (d and d.nominal is not None) else None),
                "lwr_tol": abs(d.lower_tol) if (d and d.lower_tol is not None) else (0.0 if (d and d.nominal is not None) else None),
                "measured": item.measured_value,
            })
    else:
        for idx, d in enumerate(drawing.dimensions or [], start=1):
            entries.append({
                "sr_no": d.item_no or idx,
                "dim_type": d.dim_type or "",
                "spec": d.nominal if d.nominal is not None else (d.nominal_text or d.raw_text or ""),
                "is_numeric": d.nominal is not None,
                "upr_tol": d.upper_tol if d.upper_tol is not None else (0.0 if d.nominal is not None else None),
                "lwr_tol": abs(d.lower_tol) if d.lower_tol is not None else (0.0 if d.nominal is not None else None),
                "measured": None,
            })

    # Unmerge G19:H19 footer before clearing template rows 13..20
    if "G19:H19" in [str(rng) for rng in ws.merged_cells.ranges]:
        ws.unmerge_cells("G19:H19")

    for r_clear in range(13, max(ws.max_row + 1, 22)):
        for c_clear in range(1, 12):
            ws.cell(r_clear, c_clear).value = None

    start_row = 13
    for idx, ent in enumerate(entries):
        r = start_row + idx
        if r > 17:
            _copy_row_style(ws, 14, r, max_col=11)

        ws.cell(r, 1).value = ent["sr_no"]
        ws.cell(r, 2).value = ent["dim_type"]
        ws.cell(r, 3).value = ent["spec"]

        if ent["is_numeric"]:
            ws.cell(r, 4).value = ent["upr_tol"]
            ws.cell(r, 5).value = ent["lwr_tol"]
            ws.cell(r, 6).value = f"=C{r}+D{r}"
            ws.cell(r, 7).value = f"=C{r}-E{r}"
        else:
            ws.cell(r, 4).value = None
            ws.cell(r, 5).value = None
            ws.cell(r, 6).value = None
            ws.cell(r, 7).value = None

        ws.cell(r, 8).value = ent["measured"]
        ws.cell(r, 10).value = None
        ws.cell(r, 11).value = None

    # Place footer row cleanly below the last data row (row 19 minimum to match FORMAT.xlsx)
    footer_row = max(19, start_row + len(entries) + 1)
    ws.cell(footer_row, 1).value = "FMT-QA-35 REV 02"
    ws.cell(footer_row, 1).font = Font(name="Calibri", size=11, bold=False)
    ws.cell(footer_row, 7).value = "Checked by: AJAY"
    ws.cell(footer_row, 7).font = Font(name="Calibri", size=11, bold=True)
    ws.merge_cells(start_row=footer_row, start_column=7, end_row=footer_row, end_column=8)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_fallback_excel(drawing: Drawing, items: list[InspectionPlanItem]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Dimensional Report"
    ws["A1"] = "Sahney Kirkwood Pvt Ltd"
    ws["H1"] = "Dimensional Report"
    ws.append(["Sr no", "Type", "Spec", "Upr Tol.", "Lwr Tol.", "USL", "LSL", "Measured"])
    for idx, d in enumerate(drawing.dimensions or [], start=1):
        ws.append([d.item_no or idx, d.dim_type, d.nominal or d.nominal_text, d.upper_tol, d.lower_tol, d.max_limit, d.min_limit, ""])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_dimension_excel(drawing: Drawing) -> bytes:
    return _build_sahney_format_excel(drawing, plan_items=None, template_path=DEFAULT_TEMPLATE_PATH)


def build_inspection_plan_excel(
    drawing: Drawing,
    items: list[InspectionPlanItem],
    template_path: Optional[Path] = None,
) -> bytes:
    return _build_sahney_format_excel(drawing, plan_items=items, template_path=template_path or DEFAULT_TEMPLATE_PATH)


def build_final_inspection_report_pdf(
    drawing: Drawing,
    items: list[InspectionPlanItem],
    inspector_name: str,
) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )
    styles = getSampleStyleSheet()
    story = []

    title = Paragraph(
        "<b>Q-LENS AI – FINAL DIMENSIONAL & QUALITY INSPECTION REPORT</b>",
        styles["Title"],
    )
    story.append(title)
    story.append(Spacer(1, 3 * mm))

    ok_count = sum(1 for i in items if i.result == "OK")
    ng_count = sum(1 for i in items if i.result == "NG")
    pending_count = sum(1 for i in items if i.result == "PENDING")
    overall = "REJECTED / NCR REQUIRED (NG)" if ng_count > 0 else ("ACCEPTED (ALL OK)" if items and pending_count == 0 else "IN PROGRESS")

    meta_data = [
        ["Drawing No:", drawing.drawing_no or "—", "Revision:", drawing.revision or "0", "Customer:", drawing.customer or "—"],
        ["Part No:", drawing.part_no or "—", "Part Name:", drawing.part_name or "—", "Material:", drawing.material or "—"],
        ["General Tol:", drawing.general_tolerance or "ISO 2768-mK", "Total Items:", str(len(items)), "Disposition:", overall],
        ["OK / NG / Pending:", f"{ok_count} OK / {ng_count} NG / {pending_count} Pending", "Inspector:", inspector_name, "Report Date:", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")],
    ]
    meta_table = Table(meta_data, colWidths=[30 * mm, 58 * mm, 26 * mm, 52 * mm, 26 * mm, 78 * mm])
    meta_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#E8EDEC")),
            ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#E8EDEC")),
            ("BACKGROUND", (4, 0), (4, -1), colors.HexColor("#E8EDEC")),
            ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
            ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
            ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
            ("FONTNAME", (4, 0), (4, -1), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#1B2A35")),
            ("PADDING", (0, 0), (-1, -1), 4),
        ])
    )
    story.append(meta_table)
    story.append(Spacer(1, 5 * mm))

    table_rows = [[
        "Balloon",
        "Qty",
        "Type",
        "Specification",
        "Tol. Source",
        "Min Limit",
        "Max Limit",
        "Instrument",
        "Measured",
        "Result",
    ]]
    for row in items:
        d = row.dimension
        table_rows.append([
            str(d.item_no if d else ""),
            str((d.quantity if (d and d.quantity) else 1)),
            (d.dim_type if d else "")[:14],
            ((d.nominal_text or d.raw_text) if d else "")[:24],
            (d.tol_source if d else "")[:18],
            f"{d.min_limit}" if (d and d.min_limit is not None) else "—",
            f"{d.max_limit}" if (d and d.max_limit is not None) else "—",
            (row.instrument.name if row.instrument else "—")[:28],
            f"{row.measured_value}" if row.measured_value is not None else "—",
            row.result,
        ])

    if len(table_rows) == 1:
        table_rows.append(["—", "—", "—", "No inspection plan items generated yet.", "—", "—", "—", "—", "—", "—"])

    rep_table = Table(
        table_rows,
        repeatRows=1,
        colWidths=[15 * mm, 13 * mm, 21 * mm, 35 * mm, 31 * mm, 19 * mm, 19 * mm, 52 * mm, 22 * mm, 22 * mm],
    )
    ts = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B2A35")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D2D4")),
        ("ALIGN", (0, 0), (1, -1), "CENTER"),
        ("ALIGN", (5, 1), (6, -1), "RIGHT"),
        ("ALIGN", (8, 1), (9, -1), "CENTER"),
        ("PADDING", (0, 0), (-1, -1), 3.5),
    ]
    for idx, row in enumerate(items, start=1):
        if row.result == "OK":
            ts.append(("TEXTCOLOR", (9, idx), (9, idx), colors.HexColor("#2F7D5B")))
            ts.append(("FONTNAME", (9, idx), (9, idx), "Helvetica-Bold"))
        elif row.result == "NG":
            ts.append(("TEXTCOLOR", (9, idx), (9, idx), colors.HexColor("#C93A28")))
            ts.append(("FONTNAME", (9, idx), (9, idx), "Helvetica-Bold"))
    rep_table.setStyle(TableStyle(ts))
    story.append(rep_table)
    story.append(Spacer(1, 7 * mm))

    sign_data = [
        ["Prepared / Inspected By:", inspector_name, "Approved By (QA Lead):", "__________________________", "Date:", datetime.now(timezone.utc).strftime("%Y-%m-%d")],
    ]
    sign_table = Table(sign_data, colWidths=[42 * mm, 50 * mm, 42 * mm, 64 * mm, 16 * mm, 56 * mm])
    sign_table.setStyle(
        TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
            ("FONTNAME", (0, 0), (0, 0), "Helvetica-Bold"),
            ("FONTNAME", (2, 0), (2, 0), "Helvetica-Bold"),
            ("FONTNAME", (4, 0), (4, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#1B2A35")),
            ("PADDING", (0, 0), (-1, -1), 5),
        ])
    )
    story.append(sign_table)

    doc.build(story)
    return buf.getvalue()
