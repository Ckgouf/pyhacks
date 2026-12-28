from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import fitz
from PIL import Image

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


PAPER_SIZES = {
    "a4": (595.28, 841.89),
    "letter": (612.0, 792.0),
}


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return pdf_path.with_name(f"{pdf_path.stem}_print_ready.pdf")


def preview_pdf_grayscale_print(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to prepare for printing."])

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

    norm = str(params.get("normalize_paper") or "a4")
    gray = bool(params.get("convert_grayscale", True))
    parts = []
    if gray:
        parts.append("grayscale")
    if norm != "keep":
        parts.append(f"normalize to {norm.upper()}")
    desc = " + ".join(parts) if parts else "save clean copy"

    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will prepare {total_pages} pages ({desc}) -> {output.name}",
    )


def run_pdf_grayscale_print(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_grayscale_print(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Grayscale / Print-Ready settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    convert_gray = bool(params.get("convert_grayscale", True))
    normalize = str(params.get("normalize_paper") or "a4").lower()
    dpi = max(120, min(300, int(params.get("dpi") or 200)))
    overwrite = bool(params.get("overwrite", False))

    with fitz.open(str(pdf_path)) as src:
        total = len(src)
        out = fitz.open()
        try:
            ctx.log(
                f"Preparing {total} pages of {pdf_path.name} (grayscale={convert_gray}, paper={normalize})..."
            )
            zoom = dpi / 72.0
            mat = fitz.Matrix(zoom, zoom)

            for idx, page in enumerate(src, start=1):
                src_rect = page.rect
                if normalize in PAPER_SIZES:
                    pw, ph = PAPER_SIZES[normalize]
                    if src_rect.width > src_rect.height:
                        pw, ph = ph, pw
                else:
                    pw, ph = src_rect.width, src_rect.height

                new_page = out.new_page(width=pw, height=ph)

                if convert_gray:
                    # Render in grayscale colorspace (csGRAY) so all color vectors & images become true grayscale
                    pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY, alpha=False)
                    im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=90, optimize=True)
                    new_page.insert_image(new_page.rect, stream=buf.getvalue(), keep_proportion=True)
                else:
                    new_page.show_pdf_page(new_page.rect, src, idx - 1, keep_proportion=True)

                ctx.progress(idx, total, f"Processed page {idx}/{total}", percent=8 + (idx / max(total, 1)) * 84)

            atomic_write_file(output, lambda tmp: out.save(str(tmp), deflate=True, garbage=3), overwrite=overwrite)
        finally:
            out.close()

    summary = f"Created print-ready PDF ({total} pages) -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"pages": total, "grayscale": convert_gray, "paper": normalize, "output_size_bytes": output.stat().st_size},
    )


registry.register(
    ToolSpec(
        id="pdf_grayscale_print",
        title="Grayscale / Print-Ready PDF",
        section="pdf_lifehacks",
        description="Convert PDF pages to true grayscale to save color ink and normalize mixed page sizes onto uniform A4 or Letter sheets.",
        icon="Printer",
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
                name="convert_grayscale",
                label="Convert to Grayscale (Save Color Ink)",
                type="boolean",
                required=False,
                default=True,
            ),
            ToolInputField(
                name="normalize_paper",
                label="Normalize Page Size",
                type="select",
                required=True,
                default="a4",
                options=[
                    SelectOption(label="Normalize All Pages to A4", value="a4"),
                    SelectOption(label="Normalize All Pages to US Letter", value="letter"),
                    SelectOption(label="Keep Original Page Sizes", value="keep"),
                ],
            ),
            ToolInputField(
                name="dpi",
                label="Grayscale Render DPI",
                type="select",
                required=False,
                default="200",
                visible_when={"convert_grayscale": True},
                options=[
                    SelectOption(label="150 DPI (Draft / Compact)", value="150"),
                    SelectOption(label="200 DPI (Crisp Office Print)", value="200"),
                    SelectOption(label="300 DPI (High Resolution)", value="300"),
                ],
            ),
            ToolInputField(
                name="output_path",
                label="Output Print-Ready PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_print_ready.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_grayscale_print,
        runner=run_pdf_grayscale_print,
    )
)
