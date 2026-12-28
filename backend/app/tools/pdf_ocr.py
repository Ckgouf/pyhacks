from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import fitz
import pytesseract
from PIL import Image

from ..core.plugins import ensure_tessdata_models, get_binary_path
from ..jobs import JobContext
from ..models import ExternalDependency, PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return pdf_path.with_name(f"{pdf_path.stem}_ocr.pdf")


def preview_pdf_ocr(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    lang = str(params.get("languages") or "eng+ara")
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a scanned PDF file to OCR."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    errors: list[str] = []
    if not get_binary_path("tesseract"):
        errors.append("Tesseract OCR plugin is not installed. Use the Install Tesseract button above.")

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PreviewResult(
                    valid=False,
                    errors=["This PDF is encrypted. Unlock it first before running OCR."],
                )
            total_pages = len(doc)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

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
            f"Will OCR {total_pages} page(s) with Tesseract ({lang}) into searchable PDF {output.name}"
            if valid
            else None
        ),
    )


def run_pdf_ocr(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_ocr(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid OCR settings.")

    tess_exe = get_binary_path("tesseract")
    if not tess_exe:
        raise RuntimeError("Tesseract OCR is not installed. Install it from Settings -> Plugins.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    lang_spec = str(params.get("languages") or "eng+ara")
    dpi = max(150, min(400, int(params.get("dpi") or 220)))
    overwrite = bool(params.get("overwrite", False))

    langs = [l.strip() for l in lang_spec.split("+") if l.strip()]
    ctx.log(f"Checking Tesseract language models ({', '.join(langs)})...")
    tessdata_dir = ensure_tessdata_models(langs, ctx)

    pytesseract.pytesseract.tesseract_cmd = tess_exe
    tess_config = f'--tessdata-dir "{tessdata_dir}"'

    with fitz.open(str(pdf_path)) as src_doc:
        total_pages = len(src_doc)
        ctx.log(f"Running OCR ({lang_spec}) on {total_pages} page(s) at {dpi} DPI...")
        ctx.progress(5, 100, "Starting page OCR...", percent=5.0)

        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        out_doc = fitz.open()
        try:
            for idx, page in enumerate(src_doc, start=1):
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                pil_img = Image.open(io.BytesIO(pix.tobytes("png")))
                ocr_pdf_bytes = pytesseract.image_to_pdf_or_hocr(
                    pil_img,
                    extension="pdf",
                    lang=lang_spec,
                    config=tess_config,
                )
                with fitz.open("pdf", ocr_pdf_bytes) as ocr_page_doc:
                    out_doc.insert_pdf(ocr_page_doc)

                ctx.log(f"[{idx}/{total_pages}] Embedded searchable text layer on page {idx}")
                ctx.progress(
                    idx,
                    total_pages,
                    f"OCR page {idx}/{total_pages}",
                    percent=8.0 + (idx / total_pages) * 86.0,
                )

            def _write(tmp: Path) -> None:
                out_doc.save(str(tmp), deflate=True, garbage=3)

            atomic_write_file(output, _write, overwrite=overwrite)
        finally:
            out_doc.close()

    summary = f"Created searchable OCR PDF ({total_pages} pages, {lang_spec}) -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "pages_ocrd": total_pages,
            "languages": lang_spec,
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_ocr",
        title="OCR Searchable PDF",
        section="pdf_lifehacks",
        description="Embed an invisible searchable text layer into scanned PDFs using on-demand Tesseract OCR (English + Arabic).",
        icon="ScanText",
        dependencies=[
            ExternalDependency(
                id="tesseract",
                name="Tesseract OCR (English + Arabic)",
                binary="tesseract",
                required=True,
                approx_size_mb=55,
            )
        ],
        inputs=[
            ToolInputField(
                name="pdf_path",
                label="Scanned PDF File",
                type="file",
                required=True,
                accept=["pdf"],
                inspector="pdf_info",
            ),
            ToolInputField(
                name="languages",
                label="OCR Language(s)",
                type="select",
                required=True,
                default="eng+ara",
                options=[
                    SelectOption(label="English + Arabic (eng+ara)", value="eng+ara"),
                    SelectOption(label="English Only (eng)", value="eng"),
                    SelectOption(label="Arabic Only (ara)", value="ara"),
                ],
            ),
            ToolInputField(
                name="dpi",
                label="OCR Render DPI",
                type="select",
                required=True,
                default="220",
                options=[
                    SelectOption(label="180 DPI (Faster)", value="180"),
                    SelectOption(label="220 DPI (Balanced)", value="220"),
                    SelectOption(label="300 DPI (Highest Accuracy)", value="300"),
                ],
            ),
            ToolInputField(
                name="output_path",
                label="Output Searchable PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_ocr.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_ocr,
        runner=run_pdf_ocr,
    )
)
