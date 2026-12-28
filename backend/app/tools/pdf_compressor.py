from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import fitz
from PIL import Image
from pypdf import PdfReader, PdfWriter

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, format_size


def _resolve_output(src: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return src.with_name(f"{src.stem}_compressed.pdf")


def preview_pdf_compressor(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    mode = str(params.get("mode") or "light")
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to compress."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return PreviewResult(
                valid=False,
                errors=["This PDF is encrypted. Unlock it first before compressing."],
            )
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    output = _resolve_output(pdf_path, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        return PreviewResult(
            valid=False,
            output_paths=[str(output)],
            resolved_inputs=[str(pdf_path)],
            errors=["Output path cannot overwrite the original PDF."],
        )

    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    orig_size = format_size(pdf_path.stat().st_size)
    mode_label = "Light/Lossless" if mode == "light" else "Strong (Image Downsampling)"
    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will compress {pdf_path.name} ({orig_size}) using {mode_label} -> {output.name}",
    )


def run_pdf_compressor(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_compressor(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid PDF compression settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    mode = str(params.get("mode") or "light")
    target_dpi = max(72, min(300, int(params.get("target_dpi") or 144)))
    jpeg_quality = max(25, min(95, int(params.get("image_quality") or 68)))
    overwrite = bool(params.get("overwrite", False))

    before_bytes = pdf_path.stat().st_size
    ctx.log(f"Compressing {pdf_path.name} ({format_size(before_bytes)}) in '{mode}' mode...")
    ctx.progress(5, 100, "Analyzing PDF streams...", percent=5.0)

    images_reencoded = 0

    if mode == "light":
        reader = PdfReader(str(pdf_path))
        writer = PdfWriter()
        total_pages = len(reader.pages)
        for idx, page in enumerate(reader.pages, start=1):
            writer.add_page(page)
            writer.pages[-1].compress_content_streams(level=9)
            ctx.progress(
                idx,
                total_pages,
                f"Compressing page {idx}/{total_pages} streams...",
                percent=10.0 + (idx / max(total_pages, 1)) * 70.0,
            )

        if reader.metadata:
            writer.add_metadata(reader.metadata)
        try:
            writer.compress_identical_objects(
                remove_duplicates=True, remove_unreferenced=True
            )
        except Exception:  # noqa: BLE001
            pass

        def _write_light(tmp: Path) -> None:
            with tmp.open("wb") as fh:
                writer.write(fh)

        atomic_write_file(output, _write_light, overwrite=overwrite)
        writer.close()
    else:
        # Strong mode: PyMuPDF image downsampling + garbage collection + deflate
        max_dim = max(600, int(target_dpi * 11))  # 11 inches max reference
        with fitz.open(str(pdf_path)) as doc:
            total_pages = len(doc)
            processed_xrefs: set[int] = set()

            for page_idx, page in enumerate(doc, start=1):
                for img_info in page.get_images(full=True):
                    xref = img_info[0]
                    if xref in processed_xrefs:
                        continue
                    processed_xrefs.add(xref)
                    try:
                        extracted = doc.extract_image(xref)
                        if not extracted or not extracted.get("image"):
                            continue
                        orig_stream = extracted["image"]
                        with Image.open(io.BytesIO(orig_stream)) as pil_img:
                            if pil_img.mode in ("RGBA", "LA") or (
                                pil_img.mode == "P" and "transparency" in pil_img.info
                            ):
                                bg = Image.new("RGB", pil_img.size, (255, 255, 255))
                                rgba = pil_img.convert("RGBA")
                                bg.paste(rgba, mask=rgba.split()[-1])
                                pil_img = bg
                            elif pil_img.mode != "RGB":
                                pil_img = pil_img.convert("RGB")

                            w, h = pil_img.size
                            if max(w, h) > max_dim:
                                scale = max_dim / float(max(w, h))
                                pil_img = pil_img.resize(
                                    (max(1, int(w * scale)), max(1, int(h * scale))),
                                    Image.Resampling.LANCZOS,
                                )

                            buf = io.BytesIO()
                            pil_img.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
                            new_bytes = buf.getvalue()
                            if len(new_bytes) < len(orig_stream):
                                page.replace_image(xref, stream=new_bytes)
                                images_reencoded += 1
                    except Exception:  # noqa: BLE001
                        continue

                ctx.progress(
                    page_idx,
                    total_pages,
                    f"Optimized page {page_idx}/{total_pages}",
                    percent=10.0 + (page_idx / max(total_pages, 1)) * 75.0,
                )

            ctx.log(f"Re-encoded {images_reencoded} embedded image(s). Saving compressed PDF...")

            def _write_strong(tmp: Path) -> None:
                doc.save(
                    str(tmp),
                    garbage=4,
                    deflate=True,
                    clean=True,
                    deflate_images=True,
                    deflate_fonts=True,
                )

            atomic_write_file(output, _write_strong, overwrite=overwrite)

    after_bytes = output.stat().st_size
    saved_bytes = before_bytes - after_bytes
    saved_pct = (saved_bytes / before_bytes * 100.0) if before_bytes > 0 else 0.0

    direction = f"saved {saved_pct:.1f}%" if saved_bytes >= 0 else f"grew {abs(saved_pct):.1f}% (already optimized)"
    summary = (
        f"Compressed {pdf_path.name}: {format_size(before_bytes)} -> {format_size(after_bytes)} ({direction})"
    )
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "before_bytes": before_bytes,
            "after_bytes": after_bytes,
            "saved_bytes": saved_bytes,
            "saved_percent": round(saved_pct, 1),
            "images_reencoded": images_reencoded,
            "output_size_bytes": after_bytes,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_compressor",
        title="PDF Compressor",
        section="pdf_lifehacks",
        description="Reduce PDF file size using Light/Lossless stream compression or Strong image downsampling with before/after size metrics.",
        icon="Minimize2",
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
                label="Compression Mode",
                type="select",
                required=True,
                default="light",
                options=[
                    SelectOption(label="Light / Lossless (pypdf stream compression)", value="light"),
                    SelectOption(label="Strong (PyMuPDF image downsampling)", value="strong"),
                ],
            ),
            ToolInputField(
                name="target_dpi",
                label="Image Target DPI",
                type="integer",
                required=False,
                default=144,
                min_value=72,
                max_value=300,
                visible_when={"mode": "strong"},
                description="Downsample high-resolution embedded images to this target DPI.",
            ),
            ToolInputField(
                name="image_quality",
                label="JPEG Quality (25-95)",
                type="integer",
                required=False,
                default=68,
                min_value=25,
                max_value=95,
                visible_when={"mode": "strong"},
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_compressed.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_compressor,
        runner=run_pdf_compressor,
    )
)
