from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import fitz
import img2pdf

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def _resolve_output(pdf_path: Path, mode: str, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    suffix = "repaired" if mode == "repair" else "flattened"
    return pdf_path.with_name(f"{pdf_path.stem}_{suffix}.pdf")


def preview_pdf_repair_flatten(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    mode = str(params.get("mode") or "flatten_bake")
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to repair or flatten."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    output = _resolve_output(pdf_path, mode, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        return PreviewResult(valid=False, errors=["Output path cannot overwrite the original PDF."])

    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    labels = {
        "repair": "rebuild xref table & repair structure",
        "flatten_bake": "flatten forms & annotations permanently (searchable)",
        "flatten_raster": "full lockdown rasterize every page into flat images",
    }
    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will {labels.get(mode, mode)} for {pdf_path.name} -> {output.name}",
    )


def run_pdf_repair_flatten(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_repair_flatten(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Repair/Flatten settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    mode = str(params.get("mode") or "flatten_bake")
    dpi = max(100, min(300, int(params.get("raster_dpi") or 180)))
    overwrite = bool(params.get("overwrite", False))

    with fitz.open(str(pdf_path)) as doc:
        if doc.is_encrypted:
            raise ValueError("PDF is encrypted. Unlock it first.")
        total = len(doc)

        if mode == "repair":
            ctx.log(f"Rebuilding xref table and cleaning streams for {pdf_path.name} ({total} pages)...")
            ctx.progress(45, 100, "Rebuilding PDF xref table...", percent=45.0)
            atomic_write_file(
                output,
                lambda tmp: doc.save(str(tmp), garbage=4, clean=True, deflate=True),
                overwrite=overwrite,
            )
            summary = f"Repaired & rebuilt xref table ({total} pages) -> {output.name}"
        elif mode == "flatten_bake":
            ctx.log(f"Baking annotations and form widgets permanently via doc.bake() ({total} pages)...")
            ctx.progress(35, 100, "Baking annotations & widgets...", percent=35.0)
            doc.bake(annots=True, widgets=True)
            atomic_write_file(
                output,
                lambda tmp: doc.save(str(tmp), garbage=3, deflate=True),
                overwrite=overwrite,
            )
            summary = f"Flattened annotations & forms (searchable text preserved, {total} pages) -> {output.name}"
        else:
            ctx.log(f"Rasterizing {total} pages at {dpi} DPI for full lockdown flattening...")
            zoom = dpi / 72.0
            mat = fitz.Matrix(zoom, zoom)
            streams: list[bytes] = []
            for idx, page in enumerate(doc, start=1):
                pix = page.get_pixmap(matrix=mat, alpha=False)
                streams.append(pix.tobytes("jpeg", jpg_quality=92))
                ctx.progress(idx, total, f"Rasterized page {idx}/{total}", percent=8 + (idx / max(total, 1)) * 80)

            pdf_bytes = img2pdf.convert(streams)
            atomic_write_file(output, lambda tmp: tmp.write_bytes(pdf_bytes), overwrite=overwrite)
            summary = f"Full-lockdown flattened {total} pages at {dpi} DPI -> {output.name}"

    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"mode": mode, "pages": total, "output_size_bytes": output.stat().st_size},
    )


registry.register(
    ToolSpec(
        id="pdf_repair_flatten",
        title="Repair & Flatten PDF",
        section="pdf_lifehacks",
        description="Rebuild broken xref tables on damaged PDFs, or permanently flatten form fields/annotations (searchable bake or full image lockdown).",
        icon="Wrench",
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
                label="Operation Mode",
                type="select",
                required=True,
                default="flatten_bake",
                options=[
                    SelectOption(label="Flatten Forms & Annotations (Searchable doc.bake)", value="flatten_bake"),
                    SelectOption(label="Repair Damaged PDF (Rebuild xref & Streams)", value="repair"),
                    SelectOption(label="Full Lockdown Flatten (Rasterize to Flat Images)", value="flatten_raster"),
                ],
            ),
            ToolInputField(
                name="raster_dpi",
                label="Lockdown Raster DPI",
                type="select",
                required=False,
                default="180",
                visible_when={"mode": "flatten_raster"},
                options=[
                    SelectOption(label="150 DPI (Compact)", value="150"),
                    SelectOption(label="180 DPI (Balanced)", value="180"),
                    SelectOption(label="250 DPI (High Quality)", value="250"),
                ],
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_flattened.pdf or <name>_repaired.pdf",
            ),
        ],
        preview_output=preview_pdf_repair_flatten,
        runner=run_pdf_repair_flatten,
    )
)
