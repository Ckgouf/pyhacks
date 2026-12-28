from __future__ import annotations

from pathlib import Path
from typing import Any

import fitz

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, parse_page_selection


def _resolve_output_dir(pdf_path: Path, raw_dir: object) -> Path:
    cleaned = clean_path(raw_dir)
    if cleaned:
        return Path(cleaned)
    return pdf_path.parent / f"{pdf_path.stem}_images"


def preview_pdf_to_images(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to render."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PreviewResult(
                    valid=False,
                    errors=["This PDF is encrypted. Unlock it first before rendering."],
                )
            total_pages = len(doc)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    if total_pages == 0:
        return PreviewResult(valid=False, errors=["PDF has 0 pages."])

    try:
        selected = parse_page_selection(str(params.get("page_range") or ""), total_pages)
    except ValueError as exc:
        return PreviewResult(valid=False, errors=[str(exc)], resolved_inputs=[str(pdf_path)])

    out_dir = _resolve_output_dir(pdf_path, params.get("output_dir"))
    fmt = str(params.get("image_format") or "png").lower()
    dpi = int(params.get("dpi") or 150)
    overwrite = bool(params.get("overwrite", False))

    sample_outputs = [out_dir / f"{pdf_path.stem}_page_{p:03d}.{fmt}" for p in selected]
    existing = [str(p) for p in sample_outputs if p.exists()]
    warnings: list[str] = []
    if existing and not overwrite:
        warnings.append(f"{len(existing)} target image file(s) already exist in {out_dir.name}.")

    return PreviewResult(
        valid=True,
        output_paths=[str(out_dir)],
        output_exists=len(existing) > 0,
        existing_paths=existing[:10],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will render {len(selected)} of {total_pages} pages to {fmt.upper()} at {dpi} DPI in {out_dir.name}/",
    )


def run_pdf_to_images(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_to_images(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid PDF to Images settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    out_dir = Path(preview.output_paths[0])
    fmt = str(params.get("image_format") or "png").lower()
    dpi = max(72, min(600, int(params.get("dpi") or 150)))
    overwrite = bool(params.get("overwrite", False))

    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    with fitz.open(str(pdf_path)) as doc:
        selected = parse_page_selection(str(params.get("page_range") or ""), len(doc))
        total = len(selected)
        ctx.log(f"Rendering {total} page(s) from {pdf_path.name} as {fmt.upper()} at {dpi} DPI...")
        ctx.progress(0, total, "Starting render...", percent=3.0)

        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)

        for idx, page_num in enumerate(selected, start=1):
            page = doc[page_num - 1]
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            target = out_dir / f"{pdf_path.stem}_page_{page_num:03d}.{fmt}"

            def _write(tmp: Path, p: fitz.Pixmap = pix) -> None:
                if fmt in ("jpg", "jpeg"):
                    p.save(str(tmp), output="jpeg", jpg_quality=92)
                else:
                    p.save(str(tmp), output="png")

            atomic_write_file(target, _write, overwrite=overwrite)
            saved.append(str(target))
            ctx.log(f"[{idx}/{total}] Rendered page {page_num} -> {target.name}")
            ctx.progress(idx, total, f"Rendered page {page_num}", percent=5.0 + (idx / total) * 92.0)

    summary = f"Rendered {len(saved)} pages as {fmt.upper()} ({dpi} DPI) into {out_dir.name}/"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(out_dir)],
        summary=summary,
        metrics={"pages_rendered": len(saved), "dpi": dpi, "format": fmt},
    )


registry.register(
    ToolSpec(
        id="pdf_to_images",
        title="PDF -> Images",
        section="converters",
        description="Render all pages or a custom page range from a PDF into PNG or JPG images at selectable DPI.",
        icon="FileImage",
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
                placeholder="Blank = all pages, or e.g. 1-3, 5, 8-10",
                description="Leave blank to render every page.",
            ),
            ToolInputField(
                name="image_format",
                label="Image Format",
                type="select",
                required=True,
                default="png",
                options=[
                    SelectOption(label="PNG (Lossless)", value="png"),
                    SelectOption(label="JPG (Smaller size)", value="jpg"),
                ],
            ),
            ToolInputField(
                name="dpi",
                label="Resolution (DPI)",
                type="select",
                required=True,
                default="150",
                options=[
                    SelectOption(label="100 DPI (Fast / Preview)", value="100"),
                    SelectOption(label="150 DPI (Standard)", value="150"),
                    SelectOption(label="200 DPI (Crisp)", value="200"),
                    SelectOption(label="300 DPI (Print Quality)", value="300"),
                ],
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to <name>_images/ beside the PDF",
            ),
        ],
        preview_output=preview_pdf_to_images,
        runner=run_pdf_to_images,
    )
)
