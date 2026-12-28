from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import img2pdf
from PIL import Image

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import (
    IMAGE_EXTENSIONS,
    atomic_write_file,
    clean_path,
    collect_files,
    ensure_heif_registered,
    open_image_any,
)


def _resolve_output(raw_output: object, first_input: Path) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    base_dir = first_input if first_input.is_dir() else first_input.parent
    return base_dir / "images_combined.pdf"


def preview_images_to_pdf(params: dict[str, Any]) -> PreviewResult:
    raw_inputs = params.get("inputs") or []
    natural_sort = bool(params.get("natural_sort_folders", True))
    overwrite = bool(params.get("overwrite", False))

    if not raw_inputs:
        return PreviewResult(
            valid=False,
            errors=["Add at least one image file or a folder containing images."],
        )

    files, warnings, errors = collect_files(
        raw_inputs, allowed_exts=IMAGE_EXTENSIONS, natural_sort=natural_sort
    )
    if not files and not errors:
        errors.append("No supported image files were found in the selected inputs.")

    first_valid = next(
        (
            Path(clean_path(p))
            for p in (raw_inputs if isinstance(raw_inputs, list) else [raw_inputs])
            if Path(clean_path(p)).exists()
        ),
        None,
    )
    if first_valid is None:
        return PreviewResult(valid=False, errors=errors or ["Selected paths do not exist."])

    output = _resolve_output(params.get("output_path"), first_valid)
    exists = output.exists()
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or choose another path.")

    valid = len(errors) == 0 and len(files) > 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(f) for f in files],
        warnings=warnings,
        errors=errors,
        summary=(
            f"Ready to assemble {len(files)} image{'s' if len(files) != 1 else ''} into {output.name}"
            if valid
            else None
        ),
    )


def _prepare_image_bytes(img_path: Path) -> bytes:
    img = open_image_any(img_path)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        background = Image.new("RGB", img.size, (255, 255, 255))
        rgba = img.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        img = background
    elif img.mode not in ("RGB", "L"):
        img = img.convert("RGB")

    buf = io.BytesIO()
    if img_path.suffix.lower() in (".png", ".bmp", ".gif", ".tiff", ".tif", ".psd"):
        img.save(buf, format="PNG")
    else:
        img.save(buf, format="JPEG", quality=92, optimize=True)
    return buf.getvalue()


def run_images_to_pdf(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    ensure_heif_registered()
    preview = preview_images_to_pdf(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid input images.")

    files = [Path(p) for p in preview.resolved_inputs]
    output = Path(preview.output_paths[0])
    overwrite = bool(params.get("overwrite", False))

    total = len(files)
    ctx.log(
        f"Preparing {total} image{'s' if total != 1 else ''} (supports JPG/PNG/WebP/HEIC/TIFF/BMP/GIF/PSD)..."
    )
    ctx.progress(0, total, "Processing images...", percent=5.0)

    prepared_streams: list[bytes] = []
    for idx, img_path in enumerate(files, start=1):
        ctx.log(f"[{idx}/{total}] Auto-orienting {img_path.name}")
        prepared_streams.append(_prepare_image_bytes(img_path))
        ctx.progress(
            idx, total, f"Processed {img_path.name}", percent=5.0 + (idx / total) * 75.0
        )

    ctx.log(f"Assembling PDF via img2pdf -> {output.name} ...")
    ctx.progress(total, total, "Writing PDF...", percent=88.0)

    pdf_bytes = img2pdf.convert(prepared_streams)
    atomic_write_file(output, lambda tmp: tmp.write_bytes(pdf_bytes), overwrite=overwrite)

    summary = f"Combined {total} images into {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "images_count": total,
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="images_to_pdf",
        title="Images -> Single PDF",
        section="converters",
        description="Assemble JPG, PNG, WebP, HEIC, TIFF, BMP, GIF, and Photoshop PSD images into one PDF with EXIF auto-rotate, natural sorting, and img2pdf.",
        icon="Images",
        inputs=[
            ToolInputField(
                name="inputs",
                label="Input Images or Folders",
                type="files_or_folders",
                required=True,
                accept=["jpg", "jpeg", "png", "webp", "heic", "avif", "bmp", "tiff", "tif", "gif", "psd"],
                description="Add images or folders (including TIFF, BMP, GIF, PSD). Reorder items to control page order.",
            ),
            ToolInputField(
                name="natural_sort_folders",
                label="Natural Sort for Folders",
                type="boolean",
                required=False,
                default=True,
                description="Sort folder images naturally (img2.jpg before img10.jpg).",
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to images_combined.pdf in the first input folder",
            ),
        ],
        preview_output=preview_images_to_pdf,
        runner=run_images_to_pdf,
    )
)
