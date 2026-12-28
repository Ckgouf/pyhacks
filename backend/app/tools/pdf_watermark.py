from __future__ import annotations

from pathlib import Path
from typing import Any

import fitz

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, parse_page_selection


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    h = (hex_color or "#dc2626").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (0.86, 0.15, 0.15)
    try:
        return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)
    except ValueError:
        return (0.86, 0.15, 0.15)


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return pdf_path.with_name(f"{pdf_path.stem}_watermarked.pdf")


def preview_pdf_watermark(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    text = str(params.get("watermark_text") or "").strip()
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to watermark."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    errors: list[str] = []
    if not text:
        errors.append("Enter watermark or stamp text (supports {page} and {total}).")

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PreviewResult(
                    valid=False,
                    errors=["This PDF is encrypted. Unlock it first."],
                )
            total_pages = len(doc)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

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

    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=errors,
        summary=(
            f"Will stamp '{text}' on {len(selected)} of {total_pages} pages -> {output.name}"
            if valid
            else None
        ),
    )


def run_pdf_watermark(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_watermark(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid watermark settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    template = str(params.get("watermark_text") or "DRAFT").strip()
    position = str(params.get("position") or "diagonal_center")
    font_size = max(8.0, min(144.0, float(params.get("font_size") or 48)))
    opacity = max(0.05, min(1.0, float(params.get("opacity") or 0.25)))
    rotation = float(params.get("rotation") if params.get("rotation") not in (None, "") else (45 if position == "diagonal_center" else 0))
    color = _hex_to_rgb01(str(params.get("color") or "#dc2626"))
    overwrite = bool(params.get("overwrite", False))

    with fitz.open(str(pdf_path)) as doc:
        total_pages = len(doc)
        selected = parse_page_selection(str(params.get("page_range") or ""), total_pages)
        ctx.log(
            f"Stamping '{template}' onto {len(selected)} page(s) (opacity={opacity:.2f}, rotation={rotation:.0f} deg)..."
        )
        ctx.progress(5, 100, "Applying watermark...", percent=5.0)

        for idx, page_num in enumerate(selected, start=1):
            page = doc[page_num - 1]
            rect = page.rect
            rendered_text = template.replace("{page}", str(page_num)).replace(
                "{total}", str(total_pages)
            )

            text_width = fitz.get_text_length(rendered_text, fontname="helv", fontsize=font_size)
            margin = 36.0

            if position == "diagonal_center":
                pivot = fitz.Point(rect.width / 2.0, rect.height / 2.0)
                origin = fitz.Point(pivot.x - text_width / 2.0, pivot.y + font_size * 0.35)
            elif position == "top_center":
                pivot = fitz.Point(rect.width / 2.0, margin + font_size)
                origin = fitz.Point(pivot.x - text_width / 2.0, pivot.y)
            elif position == "top_right":
                origin = fitz.Point(max(margin, rect.width - margin - text_width), margin + font_size)
                pivot = origin
            elif position == "bottom_center":
                pivot = fitz.Point(rect.width / 2.0, rect.height - margin)
                origin = fitz.Point(pivot.x - text_width / 2.0, pivot.y)
            elif position == "bottom_right":
                origin = fitz.Point(max(margin, rect.width - margin - text_width), rect.height - margin)
                pivot = origin
            else:  # bottom_left
                origin = fitz.Point(margin, rect.height - margin)
                pivot = origin

            morph = (pivot, fitz.Matrix(rotation)) if rotation % 360 != 0 else None
            page.insert_text(
                origin,
                rendered_text,
                fontname="helv",
                fontsize=font_size,
                color=color,
                fill_opacity=opacity,
                morph=morph,
                overlay=True,
            )
            ctx.progress(
                idx,
                len(selected),
                f"Stamped page {page_num}/{total_pages}",
                percent=10.0 + (idx / len(selected)) * 80.0,
            )

        def _write(tmp: Path) -> None:
            doc.save(str(tmp), deflate=True)

        atomic_write_file(output, _write, overwrite=overwrite)

    summary = f"Applied watermark to {len(selected)} pages -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"pages_stamped": len(selected), "output_size_bytes": output.stat().st_size},
    )


registry.register(
    ToolSpec(
        id="pdf_watermark",
        title="Watermark / Stamp Adder",
        section="pdf_lifehacks",
        description="Overlay customizable text stamps or page numbers ({page} of {total}) with opacity, rotation, color, and position controls.",
        icon="Stamp",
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
                name="watermark_text",
                label="Watermark / Stamp Text",
                type="text",
                required=True,
                default="DRAFT",
                placeholder="e.g. DRAFT, CONFIDENTIAL, or Page {page} of {total}",
                description="Use {page} and {total} placeholders for automatic page numbering.",
            ),
            ToolInputField(
                name="position",
                label="Position",
                type="select",
                required=True,
                default="diagonal_center",
                options=[
                    SelectOption(label="Center (Diagonal / Watermark)", value="diagonal_center"),
                    SelectOption(label="Bottom Center (Footer)", value="bottom_center"),
                    SelectOption(label="Bottom Right", value="bottom_right"),
                    SelectOption(label="Bottom Left", value="bottom_left"),
                    SelectOption(label="Top Center (Header)", value="top_center"),
                    SelectOption(label="Top Right", value="top_right"),
                ],
            ),
            ToolInputField(
                name="font_size",
                label="Font Size (pt)",
                type="integer",
                required=True,
                default=48,
                min_value=8,
                max_value=144,
            ),
            ToolInputField(
                name="opacity",
                label="Opacity (0.05 - 1.0)",
                type="number",
                required=True,
                default=0.25,
                min_value=0.05,
                max_value=1.0,
            ),
            ToolInputField(
                name="rotation",
                label="Rotation Angle (degrees)",
                type="integer",
                required=False,
                default=45,
                min_value=-180,
                max_value=180,
                description="Use 45 for diagonal stamps or 0 for straight headers/footers.",
            ),
            ToolInputField(
                name="color",
                label="Text Color",
                type="color",
                required=False,
                default="#dc2626",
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
                placeholder="Defaults to <name>_watermarked.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_watermark,
        runner=run_pdf_watermark,
    )
)
