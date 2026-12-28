from __future__ import annotations

from pathlib import Path
from typing import Any

import fitz

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, parse_page_selection


MM_TO_PT = 72.0 / 25.4
TARGET_SIZES: dict[str, tuple[float, float]] = {
    "a4": (595.28, 841.89),
    "letter": (612.0, 792.0),
    "a5": (419.53, 595.28),
    "legal": (612.0, 1008.0),
}


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return pdf_path.with_name(f"{pdf_path.stem}_cropped.pdf")


def preview_pdf_crop(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    mode = str(params.get("mode") or "trim_margins")
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to crop or resize."])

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

    errors: list[str] = []
    try:
        selected = parse_page_selection(str(params.get("page_range") or ""), total_pages)
    except ValueError as exc:
        errors.append(str(exc))
        selected = []

    output = _resolve_output(pdf_path, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        errors.append("Output path cannot overwrite the original PDF.")

    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    desc = (
        f"trim margins on {len(selected)} page(s)"
        if mode == "trim_margins"
        else f"resize {len(selected)} page(s) to {str(params.get('target_size') or 'a4').upper()}"
    )
    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=errors,
        summary=f"Will {desc} -> {output.name}" if valid else None,
    )


def run_pdf_crop(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_crop(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid crop settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    mode = str(params.get("mode") or "trim_margins")
    overwrite = bool(params.get("overwrite", False))

    with fitz.open(str(pdf_path)) as doc:
        total_pages = len(doc)
        selected = set(parse_page_selection(str(params.get("page_range") or ""), total_pages))

        if mode == "trim_margins":
            top_pt = max(0.0, float(params.get("margin_top_mm") or 0)) * MM_TO_PT
            bottom_pt = max(0.0, float(params.get("margin_bottom_mm") or 0)) * MM_TO_PT
            left_pt = max(0.0, float(params.get("margin_left_mm") or 0)) * MM_TO_PT
            right_pt = max(0.0, float(params.get("margin_right_mm") or 0)) * MM_TO_PT

            ctx.log(
                f"Trimming margins (T={top_pt:.1f}pt, B={bottom_pt:.1f}pt, L={left_pt:.1f}pt, R={right_pt:.1f}pt)..."
            )
            for idx, page in enumerate(doc, start=1):
                if idx in selected:
                    r = page.rect
                    new_rect = fitz.Rect(
                        r.x0 + left_pt,
                        r.y0 + top_pt,
                        r.x1 - right_pt,
                        r.y1 - bottom_pt,
                    )
                    if new_rect.width < 20 or new_rect.height < 20:
                        raise ValueError(
                            f"Margins are too large for page {idx} ({r.width:.0f}x{r.height:.0f} pt)."
                        )
                    page.set_cropbox(new_rect)
                ctx.progress(idx, total_pages, f"Cropped page {idx}/{total_pages}", percent=10 + (idx / total_pages) * 80)

            atomic_write_file(output, lambda tmp: doc.save(str(tmp), deflate=True), overwrite=overwrite)
        else:
            size_key = str(params.get("target_size") or "a4").lower()
            if size_key == "custom":
                tw = max(72.0, float(params.get("custom_width_mm") or 210) * MM_TO_PT)
                th = max(72.0, float(params.get("custom_height_mm") or 297) * MM_TO_PT)
            else:
                tw, th = TARGET_SIZES.get(size_key, TARGET_SIZES["a4"])

            ctx.log(f"Resizing {len(selected)} page(s) to {tw:.0f}x{th:.0f} pt...")
            out_doc = fitz.open()
            try:
                for idx in range(1, total_pages + 1):
                    src_rect = doc[idx - 1].rect
                    if idx in selected:
                        # Match landscape orientation if source page is landscape
                        pw, ph = (th, tw) if src_rect.width > src_rect.height else (tw, th)
                        new_page = out_doc.new_page(width=pw, height=ph)
                        new_page.show_pdf_page(new_page.rect, doc, idx - 1, keep_proportion=True)
                    else:
                        new_page = out_doc.new_page(width=src_rect.width, height=src_rect.height)
                        new_page.show_pdf_page(new_page.rect, doc, idx - 1)
                    ctx.progress(idx, total_pages, f"Resized page {idx}/{total_pages}", percent=10 + (idx / total_pages) * 80)

                atomic_write_file(output, lambda tmp: out_doc.save(str(tmp), deflate=True), overwrite=overwrite)
            finally:
                out_doc.close()

    summary = f"Saved cropped/resized PDF ({len(selected)} page(s) modified) -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"pages_modified": len(selected), "output_size_bytes": output.stat().st_size},
    )


registry.register(
    ToolSpec(
        id="pdf_crop",
        title="Crop & Resize PDF",
        section="pdf_lifehacks",
        description="Trim page margins (in mm) or resize/normalize PDF pages to standard A4, Letter, A5, Legal, or custom dimensions.",
        icon="Crop",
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
                name="mode",
                label="Mode",
                type="select",
                required=True,
                default="trim_margins",
                options=[
                    SelectOption(label="Trim Page Margins (mm)", value="trim_margins"),
                    SelectOption(label="Resize Pages to Target Size", value="resize"),
                ],
            ),
            ToolInputField(
                name="margin_top_mm",
                label="Top Margin Trim (mm)",
                type="number",
                required=False,
                default=10,
                min_value=0,
                visible_when={"mode": "trim_margins"},
            ),
            ToolInputField(
                name="margin_bottom_mm",
                label="Bottom Margin Trim (mm)",
                type="number",
                required=False,
                default=10,
                min_value=0,
                visible_when={"mode": "trim_margins"},
            ),
            ToolInputField(
                name="margin_left_mm",
                label="Left Margin Trim (mm)",
                type="number",
                required=False,
                default=10,
                min_value=0,
                visible_when={"mode": "trim_margins"},
            ),
            ToolInputField(
                name="margin_right_mm",
                label="Right Margin Trim (mm)",
                type="number",
                required=False,
                default=10,
                min_value=0,
                visible_when={"mode": "trim_margins"},
            ),
            ToolInputField(
                name="target_size",
                label="Target Page Size",
                type="select",
                required=False,
                default="a4",
                visible_when={"mode": "resize"},
                options=[
                    SelectOption(label="A4 (210 x 297 mm)", value="a4"),
                    SelectOption(label="US Letter (8.5 x 11 in)", value="letter"),
                    SelectOption(label="A5 (148 x 210 mm)", value="a5"),
                    SelectOption(label="US Legal", value="legal"),
                    SelectOption(label="Custom Dimensions (mm)", value="custom"),
                ],
            ),
            ToolInputField(
                name="custom_width_mm",
                label="Custom Width (mm)",
                type="number",
                required=False,
                default=210,
                min_value=30,
                visible_when={"mode": "resize", "target_size": "custom"},
            ),
            ToolInputField(
                name="custom_height_mm",
                label="Custom Height (mm)",
                type="number",
                required=False,
                default=297,
                min_value=30,
                visible_when={"mode": "resize", "target_size": "custom"},
            ),
            ToolInputField(
                name="page_range",
                label="Page Range (Optional)",
                type="text",
                required=False,
                placeholder="Blank = all pages, or e.g. 1-3, 5",
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_cropped.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_crop,
        runner=run_pdf_crop,
    )
)
