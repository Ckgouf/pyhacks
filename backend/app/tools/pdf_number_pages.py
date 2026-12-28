from __future__ import annotations

from pathlib import Path
from typing import Any

import fitz

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    h = (hex_color or "#27272a").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (0.15, 0.15, 0.17)
    try:
        return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)
    except ValueError:
        return (0.15, 0.15, 0.17)


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return pdf_path.with_name(f"{pdf_path.stem}_numbered.pdf")


def preview_pdf_number_pages(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to add page numbers."])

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

    output = _resolve_output(pdf_path, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        return PreviewResult(valid=False, errors=["Output path cannot overwrite the original PDF."])

    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    fmt = str(params.get("format_template") or "Page {page} of {total}")
    sample = fmt.replace("{page}", str(int(params.get("start_number") or 1))).replace(
        "{total}", str(total_pages)
    )
    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will number {total_pages} pages (e.g. '{sample}') -> {output.name}",
    )


def run_pdf_number_pages(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_number_pages(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid page numbering settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    position = str(params.get("position") or "bottom_center")
    fmt_tpl = str(params.get("format_template") or "Page {page} of {total}")
    start_num = int(params.get("start_number") or 1)
    skip_first = bool(params.get("skip_first_page", False))
    font_size = max(7.0, min(48.0, float(params.get("font_size") or 11)))
    margin_pt = max(12.0, min(90.0, float(params.get("margin_pt") or 28)))
    color = _hex_to_rgb01(str(params.get("color") or "#27272a"))
    overwrite = bool(params.get("overwrite", False))

    with fitz.open(str(pdf_path)) as doc:
        total = len(doc)
        numbered = 0
        ctx.log(f"Numbering {total} pages using template '{fmt_tpl}' at {position}...")

        for idx, page in enumerate(doc, start=1):
            if skip_first and idx == 1:
                continue
            display_num = start_num + (idx - 1) - (1 if skip_first else 0)
            display_total = start_num + total - 1 - (1 if skip_first else 0)
            label = fmt_tpl.replace("{page}", str(display_num)).replace(
                "{total}", str(display_total)
            )
            rect = page.rect
            tw = fitz.get_text_length(label, fontname="helv", fontsize=font_size)

            if "top" in position:
                y = margin_pt + font_size
            else:
                y = rect.height - margin_pt

            if "left" in position:
                x = margin_pt
            elif "right" in position:
                x = max(margin_pt, rect.width - margin_pt - tw)
            else:
                x = max(margin_pt, (rect.width - tw) / 2.0)

            page.insert_text(
                fitz.Point(x, y),
                label,
                fontname="helv",
                fontsize=font_size,
                color=color,
                overlay=True,
            )
            numbered += 1
            ctx.progress(idx, total, f"Numbered page {idx}/{total}", percent=10 + (idx / total) * 82)

        atomic_write_file(output, lambda tmp: doc.save(str(tmp), deflate=True), overwrite=overwrite)

    summary = f"Added page numbers to {numbered} pages -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"pages_numbered": numbered, "output_size_bytes": output.stat().st_size},
    )


registry.register(
    ToolSpec(
        id="pdf_number_pages",
        title="Number PDF Pages",
        section="pdf_lifehacks",
        description="Stamp clean page numbers onto headers or footers with customizable format, font size, starting number, and cover-page skip.",
        icon="Hash",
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
                name="position",
                label="Position",
                type="select",
                required=True,
                default="bottom_center",
                options=[
                    SelectOption(label="Bottom Center", value="bottom_center"),
                    SelectOption(label="Bottom Right", value="bottom_right"),
                    SelectOption(label="Bottom Left", value="bottom_left"),
                    SelectOption(label="Top Center", value="top_center"),
                    SelectOption(label="Top Right", value="top_right"),
                    SelectOption(label="Top Left", value="top_left"),
                ],
            ),
            ToolInputField(
                name="format_template",
                label="Number Format",
                type="text",
                required=True,
                default="Page {page} of {total}",
                placeholder="{page} | Page {page} of {total} | {page}/{total}",
                description="Use {page} and {total} placeholders.",
            ),
            ToolInputField(
                name="start_number",
                label="Starting Number",
                type="integer",
                required=False,
                default=1,
                min_value=0,
            ),
            ToolInputField(
                name="skip_first_page",
                label="Skip Cover Page (Page 1)",
                type="boolean",
                required=False,
                default=False,
            ),
            ToolInputField(
                name="font_size",
                label="Font Size (pt)",
                type="integer",
                required=False,
                default=11,
                min_value=7,
                max_value=48,
            ),
            ToolInputField(
                name="margin_pt",
                label="Edge Margin (pt)",
                type="integer",
                required=False,
                default=28,
                min_value=12,
                max_value=90,
            ),
            ToolInputField(
                name="color",
                label="Text Color",
                type="color",
                required=False,
                default="#27272a",
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_numbered.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_number_pages,
        runner=run_pdf_number_pages,
    )
)
