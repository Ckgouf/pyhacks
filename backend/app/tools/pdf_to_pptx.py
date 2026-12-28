from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import fitz
from pptx import Presentation
from pptx.util import Inches

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, parse_page_selection


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pptx" else out.with_suffix(".pptx")
    return pdf_path.with_name(f"{pdf_path.stem}_slides.pptx")


def preview_pdf_to_pptx(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to convert into PowerPoint slides."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PreviewResult(valid=False, errors=["This PDF is encrypted. Unlock it first."])
            total_pages = len(doc)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    try:
        selected = parse_page_selection(str(params.get("page_range") or ""), total_pages)
    except ValueError as exc:
        return PreviewResult(valid=False, errors=[str(exc)], resolved_inputs=[str(pdf_path)])

    output = _resolve_output(pdf_path, params.get("output_path"))
    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will convert {len(selected)} PDF page(s) into PowerPoint slides -> {output.name}",
    )


def run_pdf_to_pptx(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_to_pptx(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid PDF -> PPTX settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    dpi = max(96, min(300, int(params.get("dpi") or 180)))
    include_notes = bool(params.get("include_speaker_notes", True))
    overwrite = bool(params.get("overwrite", False))

    prs = Presentation()
    blank_layout = prs.slide_layouts[6]

    with fitz.open(str(pdf_path)) as doc:
        selected = parse_page_selection(str(params.get("page_range") or ""), len(doc))
        first_rect = doc[selected[0] - 1].rect
        # Match slide aspect ratio to first page dimensions (in inches, clamped neatly)
        prs.slide_width = Inches(max(4.0, min(20.0, first_rect.width / 72.0)))
        prs.slide_height = Inches(max(4.0, min(20.0, first_rect.height / 72.0)))

        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        total = len(selected)

        ctx.log(f"Converting {total} page(s) of {pdf_path.name} to PowerPoint slides at {dpi} DPI...")
        ctx.progress(5, 100, "Rendering slides...", percent=5.0)

        for idx, page_num in enumerate(selected, start=1):
            page = doc[page_num - 1]
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            img_stream = io.BytesIO(pix.tobytes("png"))

            slide = prs.slides.add_slide(blank_layout)
            # Fit image cleanly onto slide preserving aspect ratio
            slide_w = prs.slide_width
            slide_h = prs.slide_height
            img_aspect = pix.width / max(pix.height, 1)
            slide_aspect = slide_w / max(slide_h, 1)
            if img_aspect >= slide_aspect:
                pic_w = slide_w
                pic_h = int(slide_w / img_aspect)
                left = 0
                top = (slide_h - pic_h) // 2
            else:
                pic_h = slide_h
                pic_w = int(slide_h * img_aspect)
                top = 0
                left = (slide_w - pic_w) // 2

            slide.shapes.add_picture(img_stream, left, top, width=pic_w, height=pic_h)

            if include_notes:
                txt = page.get_text("text").strip()
                if txt:
                    slide.notes_slide.notes_text_frame.text = txt

            ctx.log(f"[{idx}/{total}] Added slide from page {page_num}")
            ctx.progress(idx, total, f"Built slide {idx}/{total}", percent=8.0 + (idx / total) * 82.0)

    atomic_write_file(output, lambda tmp: prs.save(str(tmp)), overwrite=overwrite)

    summary = f"Created {len(prs.slides)}-slide PowerPoint deck -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "slides_created": len(prs.slides),
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_to_pptx",
        title="PDF -> PowerPoint (PPTX)",
        section="converters",
        description="Convert PDF pages into crisp PowerPoint (.pptx) slides with matching aspect ratio and optional extracted text speaker notes.",
        icon="MonitorPlay",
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
                name="page_range",
                label="Page Range (Optional)",
                type="text",
                required=False,
                placeholder="Blank = all pages, or e.g. 1-5",
            ),
            ToolInputField(
                name="dpi",
                label="Slide Render Quality (DPI)",
                type="select",
                required=True,
                default="180",
                options=[
                    SelectOption(label="120 DPI (Lighter File)", value="120"),
                    SelectOption(label="180 DPI (Crisp Presentation)", value="180"),
                    SelectOption(label="240 DPI (High Resolution)", value="240"),
                ],
            ),
            ToolInputField(
                name="include_speaker_notes",
                label="Copy Page Text into Speaker Notes",
                type="boolean",
                required=False,
                default=True,
            ),
            ToolInputField(
                name="output_path",
                label="Output PPTX Path (Optional)",
                type="save_file",
                required=False,
                accept=["pptx"],
                save_default_ext="pptx",
                placeholder="Defaults to <name>_slides.pptx beside the PDF",
            ),
        ],
        preview_output=preview_pdf_to_pptx,
        runner=run_pdf_to_pptx,
    )
)
