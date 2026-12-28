from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import fitz

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


SHEET_SIZES = {
    "a4": (595.28, 841.89),
    "letter": (612.0, 792.0),
}


def _resolve_output(pdf_path: Path, layout: str, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return pdf_path.with_name(f"{pdf_path.stem}_{layout}.pdf")


def _booklet_order(total_pages: int) -> list[tuple[int | None, int | None]]:
    """Return saddle-stitch folded booklet pairs (left_idx, right_idx) padded to a multiple of 4."""
    padded = math.ceil(total_pages / 4) * 4
    slots: list[int | None] = [i if i < total_pages else None for i in range(padded)]
    pairs: list[tuple[int | None, int | None]] = []
    left, right = 0, padded - 1
    sheet = 0
    while left < right:
        if sheet % 2 == 0:
            # Front side of sheet: (last, first)
            pairs.append((slots[right], slots[left]))
        else:
            # Back side of sheet: (second, second-to-last)
            pairs.append((slots[left], slots[right]))
        left += 1
        right -= 1
        sheet += 1
    return pairs


def preview_pdf_nup_booklet(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    layout = str(params.get("layout") or "2up")
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PreviewResult(valid=False, errors=["PDF is encrypted. Unlock it first."])
            total_pages = len(doc)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    output = _resolve_output(pdf_path, layout, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        return PreviewResult(valid=False, errors=["Output path cannot overwrite the original PDF."])

    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    out_sheets = (
        math.ceil(total_pages / 4) * 2
        if layout == "booklet"
        else math.ceil(total_pages / (4 if layout == "4up" else 2))
    )
    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will impose {total_pages} pages into {out_sheets} {layout.upper()} sheet(s) -> {output.name}",
    )


def run_pdf_nup_booklet(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_nup_booklet(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid N-up / Booklet settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    layout = str(params.get("layout") or "2up")
    sheet_key = str(params.get("sheet_size") or "a4").lower()
    margin = max(0.0, min(48.0, float(params.get("margin_pt") if params.get("margin_pt") not in (None, "") else 12)))
    overwrite = bool(params.get("overwrite", False))

    short_side, long_side = SHEET_SIZES.get(sheet_key, SHEET_SIZES["a4"])

    with fitz.open(str(pdf_path)) as src:
        total = len(src)
        out = fitz.open()
        try:
            ctx.log(f"Imposing {total} pages of {pdf_path.name} in '{layout}' layout...")

            if layout == "booklet":
                pairs = _booklet_order(total)
                w, h = long_side, short_side  # Landscape sheet for 2-page booklet spread
                half_w = (w - 3 * margin) / 2.0
                slot_h = h - 2 * margin
                for idx, (left_i, right_i) in enumerate(pairs, start=1):
                    page = out.new_page(width=w, height=h)
                    if left_i is not None:
                        r_left = fitz.Rect(margin, margin, margin + half_w, margin + slot_h)
                        page.show_pdf_page(r_left, src, left_i, keep_proportion=True)
                    if right_i is not None:
                        r_right = fitz.Rect(2 * margin + half_w, margin, w - margin, margin + slot_h)
                        page.show_pdf_page(r_right, src, right_i, keep_proportion=True)
                    ctx.progress(idx, len(pairs), f"Built booklet side {idx}/{len(pairs)}", percent=10 + (idx / len(pairs)) * 82)
            elif layout == "2up":
                w, h = long_side, short_side  # Landscape sheet holding 2 pages side-by-side
                half_w = (w - 3 * margin) / 2.0
                slot_h = h - 2 * margin
                sheets = math.ceil(total / 2)
                for s in range(sheets):
                    page = out.new_page(width=w, height=h)
                    p0, p1 = s * 2, s * 2 + 1
                    page.show_pdf_page(
                        fitz.Rect(margin, margin, margin + half_w, margin + slot_h),
                        src,
                        p0,
                        keep_proportion=True,
                    )
                    if p1 < total:
                        page.show_pdf_page(
                            fitz.Rect(2 * margin + half_w, margin, w - margin, margin + slot_h),
                            src,
                            p1,
                            keep_proportion=True,
                        )
                    ctx.progress(s + 1, sheets, f"Built 2-up sheet {s + 1}/{sheets}", percent=10 + ((s + 1) / sheets) * 82)
            else:
                # 4-up: 2x2 grid on portrait sheet
                w, h = short_side, long_side
                cell_w = (w - 3 * margin) / 2.0
                cell_h = (h - 3 * margin) / 2.0
                sheets = math.ceil(total / 4)
                rects = [
                    fitz.Rect(margin, margin, margin + cell_w, margin + cell_h),
                    fitz.Rect(2 * margin + cell_w, margin, w - margin, margin + cell_h),
                    fitz.Rect(margin, 2 * margin + cell_h, margin + cell_w, h - margin),
                    fitz.Rect(2 * margin + cell_w, 2 * margin + cell_h, w - margin, h - margin),
                ]
                for s in range(sheets):
                    page = out.new_page(width=w, height=h)
                    for slot in range(4):
                        p_idx = s * 4 + slot
                        if p_idx < total:
                            page.show_pdf_page(rects[slot], src, p_idx, keep_proportion=True)
                    ctx.progress(s + 1, sheets, f"Built 4-up sheet {s + 1}/{sheets}", percent=10 + ((s + 1) / sheets) * 82)

            out_count = len(out)
            atomic_write_file(output, lambda tmp: out.save(str(tmp), deflate=True), overwrite=overwrite)
        finally:
            out.close()

    summary = f"Created {out_count}-sheet {layout.upper()} PDF from {total} pages -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"source_pages": total, "output_sheets": out_count, "output_size_bytes": output.stat().st_size},
    )


registry.register(
    ToolSpec(
        id="pdf_nup_booklet",
        title="N-up & Booklet Layout",
        section="pdf_lifehacks",
        description="Impose 2-up or 4-up pages per sheet, or reorder pages into a saddle-stitch folded booklet ready for double-sided printing.",
        icon="BookOpen",
        inputs=[
            ToolInputField(
                name="pdf_path",
                label="Source PDF File",
                type="file",
                required=True,
                accept=["pdf"],
                inspector="pdf_info",
            ),
            ToolInputField(
                name="layout",
                label="Imposition Layout",
                type="select",
                required=True,
                default="2up",
                options=[
                    SelectOption(label="2-up (2 Pages per Landscape Sheet)", value="2up"),
                    SelectOption(label="4-up (2x2 Grid per Sheet)", value="4up"),
                    SelectOption(label="Folded Booklet (Saddle-Stitch Print Order)", value="booklet"),
                ],
            ),
            ToolInputField(
                name="sheet_size",
                label="Paper Sheet Size",
                type="select",
                required=True,
                default="a4",
                options=[
                    SelectOption(label="A4", value="a4"),
                    SelectOption(label="US Letter", value="letter"),
                ],
            ),
            ToolInputField(
                name="margin_pt",
                label="Sheet Margin & Gutter (pt)",
                type="integer",
                required=False,
                default=12,
                min_value=0,
                max_value=48,
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_<layout>.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_nup_booklet,
        runner=run_pdf_nup_booklet,
    )
)
