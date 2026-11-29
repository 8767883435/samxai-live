"""
Enhanced Excel Template Scanner, Row Builder & Format Painter Engine (v4).

Updates in v4:
- Expands COLUMN_ALIASES for Upper Tolerance & Lower Tolerance headings (including
  "upper tol", "upper tolerance", "up tol", "+tol", "tol +", "max tol", "lower tol",
  "lower tolerance", "lo tol", "low tol", "-tol", "tol -", "min tol").
- Preserves footer/sign-off rows when extra rows are inserted and format-paints
  every row consistently from the template's prototype row.
"""

from __future__ import annotations

import io
import re
from copy import copy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.worksheet.cell_range import CellRange

from ..models import Drawing, InspectionPlanItem

FOOTER_KEYWORDS = (
    "inspected by",
    "approved by",
    "prepared by",
    "checked by",
    "reviewed by",
    "qa lead",
    "quality lead",
    "signature",
    "sign off",
    "sign-off",
    "authorized sign",
    "disposition",
    "overall result",
    "total ok",
    "total ng",
)

COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "balloon": (
        "balloon",
        "balloon no",
        "balloon #",
        "bal no",
        "bal #",
        "ballon",
        "sl. no",
        "sl no",
        "sr. no",
        "sr no",
        "s.no",
        "item no",
        "char no",
    ),
    "quantity": (
        "qty",
        "quantity",
        "nos",
        "no. of pcs",
        "pcs",
        "count",
    ),
    "dim_type": (
        "dim type",
        "dimension type",
        "type",
        "char type",
        "characteristic type",
        "category",
        "kind",
    ),
    "spec": (
        "spec",
        "specification",
        "callout",
        "dimension",
        "dim value",
        "feature",
        "characteristic",
        "raw text",
        "note",
        "drawing note",
    ),
    "nominal": (
        "nominal",
        "nom",
        "nom. size",
        "nominal size",
        "basic size",
        "target",
    ),
    "upper_tol": (
        "upper tol",
        "upper tolerance",
        "up tol",
        "tol +",
        "+tol",
        "plus tol",
        "utol",
    ),
    "lower_tol": (
        "lower tol",
        "lower tolerance",
        "lo tol",
        "low tol",
        "tol -",
        "-tol",
        "minus tol",
        "ltol",
    ),
    "min_limit": (
        "min limit",
        "minimum limit",
        "min tol",
        "min val",
        "min value",
        "low limit",
        "lsl",
    ),
    "max_limit": (
        "max limit",
        "maximum limit",
        "max tol",
        "max val",
        "max value",
        "high limit",
        "usl",
    ),
    "unit": (
        "unit",
        "uom",
    ),
    "method": (
        "method",
        "inspection method",
        "test method",
        "check method",
        "eval method",
    ),
    "instrument": (
        "instrument",
        "measuring instrument",
        "gauge",
        "gage",
        "equipment",
        "tool",
        "measuring aid",
    ),
    "frequency": (
        "frequency",
        "freq",
        "sampling",
        "sample size",
        "interval",
    ),
    "measured": (
        "actual",
        "actual reading",
        "actual value",
        "measured",
        "measured value",
        "observed",
        "observed value",
        "reading",
    ),
    "result": (
        "result",
        "status",
        "ok/ng",
        "ok / ng",
        "ok-ng",
        "verdict",
        "pass/fail",
    ),
    "remarks": (
        "remarks",
        "remark",
        "comment",
        "comments",
        "observation",
        "observations",
        "note",
    ),
}


def _norm_header(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\n", " ").replace("\n", " ")).strip().lower()


def copy_cell_style(src_cell, dst_cell) -> None:
    if isinstance(dst_cell, MergedCell):
        return
    if src_cell.has_style:
        dst_cell.font = copy(src_cell.font)
        dst_cell.fill = copy(src_cell.fill)
        dst_cell.border = copy(src_cell.border)
        dst_cell.alignment = copy(src_cell.alignment)
    if src_cell.number_format:
        dst_cell.number_format = src_cell.number_format


def paint_row_format(ws, template_row_idx: int, target_row_idx: int, max_col: int) -> None:
    if ws.row_dimensions[template_row_idx].height is not None:
        ws.row_dimensions[target_row_idx].height = ws.row_dimensions[template_row_idx].height
    for c_idx in range(1, max_col + 1):
        src = ws.cell(row=template_row_idx, column=c_idx)
        dst = ws.cell(row=target_row_idx, column=c_idx)
        copy_cell_style(src, dst)


def set_cell_safe(ws, row: int, col: int, value: Any) -> None:
    cell = ws.cell(row=row, column=col)
    if isinstance(cell, MergedCell):
        for rng in ws.merged_cells.ranges:
            if rng.min_row <= row <= rng.max_row and rng.min_col <= col <= rng.max_col:
                anchor = ws.cell(row=rng.min_row, column=rng.min_col)
                if not isinstance(anchor, MergedCell):
                    anchor.value = value
                return
        return
    cell.value = value


def _is_footer_row(ws, row_idx: int, max_col: int) -> bool:
    texts: list[str] = []
    for c_idx in range(1, max_col + 1):
        val = ws.cell(row=row_idx, column=c_idx).value
        if isinstance(val, str) and val.strip():
            texts.append(_norm_header(val))
    if not texts:
        return False
    combined = " | ".join(texts)
    return any(kw in combined for kw in FOOTER_KEYWORDS)


def _shift_rows_and_merges_down(ws, from_row: int, shift_by: int, max_col: int) -> None:
    if shift_by <= 0 or from_row > ws.max_row:
        return

    old_max_row = ws.max_row
    shifted_ranges: list[CellRange] = []
    to_unmerge: list[CellRange] = []
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row >= from_row:
            to_unmerge.append(rng)
            shifted_ranges.append(
                CellRange(
                    min_col=rng.min_col,
                    min_row=rng.min_row + shift_by,
                    max_col=rng.max_col,
                    max_row=rng.max_row + shift_by,
                )
            )
    for rng in to_unmerge:
        ws.unmerge_cells(str(rng))

    snapshots: dict[int, tuple[Optional[float], list[tuple[int, Any, Any, Any, Any, Any, Optional[str]]]]] = {}
    for r in range(old_max_row, from_row - 1, -1):
        rh = ws.row_dimensions[r].height
        row_cells = []
        for c in range(1, max_col + 1):
            cell = ws.cell(row=r, column=c)
            row_cells.append((
                c,
                cell.value,
                copy(cell.font) if cell.has_style else None,
                copy(cell.fill) if cell.has_style else None,
                copy(cell.border) if cell.has_style else None,
                copy(cell.alignment) if cell.has_style else None,
                cell.number_format,
            ))
        snapshots[r] = (rh, row_cells)

    for r in range(from_row, old_max_row + 1):
        ws.row_dimensions[r].height = None
        for c in range(1, max_col + 1):
            ws.cell(row=r, column=c).value = None

    for r in range(old_max_row, from_row - 1, -1):
        nr = r + shift_by
        rh, row_cells = snapshots[r]
        if rh is not None:
            ws.row_dimensions[nr].height = rh
        for c, val, fnt, fl, brd, aln, num_fmt in row_cells:
            dst = ws.cell(row=nr, column=c)
            dst.value = val
            if fnt is not None:
                dst.font = fnt
            if fl is not None:
                dst.fill = fl
            if brd is not None:
                dst.border = brd
            if aln is not None:
                dst.alignment = aln
            if num_fmt:
                dst.number_format = num_fmt

    for new_rng in shifted_ranges:
        ws.merge_cells(str(new_rng))


def _populate_title_block(ws, drawing: Drawing) -> None:
    meta_map = {
        "drawing_no": drawing.drawing_no or "",
        "revision": drawing.revision or "",
        "part_no": drawing.part_no or "",
        "part_name": drawing.part_name or "",
        "customer": drawing.customer or "",
        "material": drawing.material or "",
        "general_tolerance": drawing.general_tolerance or "",
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }
    replacements = {f"{{{{{k}}}}}": v for k, v in meta_map.items()}

    for row in ws.iter_rows():
        for cell in row:
            if not isinstance(cell, MergedCell) and isinstance(cell.value, str) and "{{" in cell.value:
                val = cell.value
                for k, v in replacements.items():
                    val = val.replace(k, v)
                cell.value = val

    for r_idx in range(1, min(ws.max_row + 1, 30)):
        for c_idx in range(1, min(ws.max_column + 1, 20)):
            lbl = ws.cell(row=r_idx, column=c_idx).value
            if not isinstance(lbl, str):
                continue
            low = _norm_header(lbl)
            if c_idx + 1 > ws.max_column:
                continue
            target_cell = ws.cell(row=r_idx, column=c_idx + 1)
            if isinstance(target_cell, MergedCell) or target_cell.value not in (None, ""):
                continue
            if "drawing no" in low or "dwg no" in low or "drg no" in low:
                set_cell_safe(ws, r_idx, c_idx + 1, meta_map["drawing_no"])
            elif "rev" in low:
                set_cell_safe(ws, r_idx, c_idx + 1, meta_map["revision"])
            elif "part no" in low or "item code" in low:
                set_cell_safe(ws, r_idx, c_idx + 1, meta_map["part_no"])
            elif "part name" in low or "description" in low:
                set_cell_safe(ws, r_idx, c_idx + 1, meta_map["part_name"])
            elif "customer" in low or "client" in low:
                set_cell_safe(ws, r_idx, c_idx + 1, meta_map["customer"])
            elif "material" in low:
                set_cell_safe(ws, r_idx, c_idx + 1, meta_map["material"])
            elif "tolerance" in low or "iso 2768" in low:
                set_cell_safe(ws, r_idx, c_idx + 1, meta_map["general_tolerance"])


def _score_column_match(htxt: str, field_key: str) -> int:
    aliases = COLUMN_ALIASES.get(field_key, ())
    best = 0
    for alias in aliases:
        if htxt == alias:
            best = max(best, 100)
        elif htxt.startswith(alias + " ") or htxt.endswith(" " + alias) or f" {alias} " in htxt:
            best = max(best, 80)
        elif alias in htxt:
            best = max(best, 50)
    return best


def _detect_table_header_and_columns(ws) -> tuple[int, dict[str, int]]:
    best_row: Optional[int] = None
    best_map: dict[str, int] = {}
    best_total_score = 0

    for r_idx in range(1, min(ws.max_row + 1, 80)):
        row_vals: dict[int, str] = {}
        for c_idx in range(1, ws.max_column + 1):
            raw = ws.cell(row=r_idx, column=c_idx).value
            if isinstance(raw, str) and raw.strip():
                row_vals[c_idx] = _norm_header(raw)

        if not row_vals:
            continue

        scored: list[tuple[int, str, int]] = []
        for c_idx, htxt in row_vals.items():
            for field_key in COLUMN_ALIASES:
                sc = _score_column_match(htxt, field_key)
                if sc > 0:
                    scored.append((sc, field_key, c_idx))

        scored.sort(key=lambda t: t[0], reverse=True)
        used_fields: set[str] = set()
        used_cols: set[int] = set()
        mapped: dict[str, int] = {}
        total_sc = 0

        for sc, field_key, c_idx in scored:
            if field_key in used_fields or c_idx in used_cols:
                continue
            used_fields.add(field_key)
            used_cols.add(c_idx)
            mapped[field_key] = c_idx
            total_sc += sc

        if len(mapped) >= 2 and total_sc > best_total_score:
            best_total_score = total_sc
            best_row = r_idx
            best_map = mapped

    if best_row is not None:
        return best_row, best_map

    return 1, {
        "balloon": 1,
        "quantity": 2,
        "dim_type": 3,
        "spec": 4,
        "nominal": 5,
        "upper_tol": 6,
        "lower_tol": 7,
        "min_limit": 8,
        "max_limit": 9,
        "instrument": 10,
        "measured": 11,
        "result": 12,
    }


def _find_footer_start_row(ws, start_row: int, max_col: int) -> Optional[int]:
    for r in range(start_row, ws.max_row + 1):
        if _is_footer_row(ws, r, max_col):
            return r
    return None


def build_filled_template_bytes(
    template_path: Path,
    drawing: Drawing,
    items: list[InspectionPlanItem],
) -> bytes:
    wb = load_workbook(str(template_path))
    ws = wb.active

    _populate_title_block(ws, drawing)

    header_row_idx, col_map = _detect_table_header_and_columns(ws)
    start_row = header_row_idx + 1
    max_col = max(ws.max_column, max(col_map.values(), default=12))
    proto_row_idx = start_row

    footer_row = _find_footer_start_row(ws, start_row=start_row, max_col=max_col)
    if footer_row is not None and footer_row > start_row:
        available_rows = max(1, footer_row - start_row)
    else:
        available_rows = max(1, (ws.max_row - start_row + 1) if ws.max_row >= start_row else 1)

    needed_rows = len(items)
    if needed_rows > available_rows:
        extra = needed_rows - available_rows
        if footer_row is not None and footer_row > start_row:
            _shift_rows_and_merges_down(ws, from_row=footer_row, shift_by=extra, max_col=max_col)
        else:
            ws.insert_rows(start_row + available_rows, amount=extra)

    for idx in range(needed_rows):
        r = start_row + idx
        if r != proto_row_idx:
            paint_row_format(ws, template_row_idx=proto_row_idx, target_row_idx=r, max_col=max_col)

    for idx, item in enumerate(items):
        r = start_row + idx
        d = item.dimension
        row_values = {
            "balloon": d.item_no if d else idx + 1,
            "quantity": d.quantity if (d and d.quantity) else 1,
            "dim_type": d.dim_type if d else "",
            "spec": (d.nominal_text or d.raw_text) if d else "",
            "nominal": d.nominal if d else None,
            "upper_tol": d.upper_tol if d else None,
            "lower_tol": d.lower_tol if d else None,
            "min_limit": d.min_limit if d else None,
            "max_limit": d.max_limit if d else None,
            "unit": d.unit if d else "mm",
            "method": item.method,
            "instrument": (f"[{item.instrument.code}] {item.instrument.name}" if item.instrument else ""),
            "frequency": item.frequency,
            "measured": item.measured_value,
            "result": item.result,
            "remarks": item.remarks or (d.zone_or_note if d else ""),
        }
        for key, c_idx in col_map.items():
            if key in row_values and row_values[key] is not None:
                set_cell_safe(ws, r, c_idx, row_values[key])

    out_buf = io.BytesIO()
    wb.save(out_buf)
    return out_buf.getvalue()
