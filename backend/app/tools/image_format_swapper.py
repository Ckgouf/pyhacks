from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import (
    IMAGE_EXTENSIONS,
    atomic_write_file,
    clean_path,
    collect_files,
    ensure_heif_registered,
)


def _resolve_output_dir(first_input: Path, target_format: str, raw_dir: object) -> Path:
    cleaned = clean_path(raw_dir)
    if cleaned:
        return Path(cleaned)
    base_dir = first_input if first_input.is_dir() else first_input.parent
    return base_dir / f"converted_{target_format.lower()}"


def preview_image_format_swapper(params: dict[str, Any]) -> PreviewResult:
    raw_inputs = params.get("inputs") or []
    target_format = str(params.get("target_format") or "jpg").lower()
    overwrite = bool(params.get("overwrite", False))

    if not raw_inputs:
        return PreviewResult(valid=False, errors=["Add images or a folder of images to convert."])

    files, warnings, errors = collect_files(
        raw_inputs, allowed_exts=IMAGE_EXTENSIONS, natural_sort=True
    )
    if not files and not errors:
        errors.append("No supported image files found.")

    first_valid = next(
        (Path(clean_path(p)) for p in (raw_inputs if isinstance(raw_inputs, list) else [raw_inputs]) if Path(clean_path(p)).exists()),
        None,
    )
    if first_valid is None:
        return PreviewResult(valid=False, errors=errors or ["Selected input paths do not exist."])

    out_dir = _resolve_output_dir(first_valid, target_format, params.get("output_dir"))
    ext = "jpg" if target_format == "jpeg" else target_format
    existing = [str(out_dir / f"{f.stem}.{ext}") for f in files if (out_dir / f"{f.stem}.{ext}").exists()]
    if existing and not overwrite:
        warnings.append(f"{len(existing)} converted file(s) already exist in {out_dir.name}/.")

    valid = len(errors) == 0 and len(files) > 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(out_dir)],
        output_exists=len(existing) > 0,
        existing_paths=existing[:10],
        resolved_inputs=[str(f) for f in files],
        warnings=warnings,
        errors=errors,
        summary=(
            f"Will convert {len(files)} image{'s' if len(files) != 1 else ''} to .{ext.upper()} in {out_dir.name}/"
            if valid
            else None
        ),
    )


def run_image_format_swapper(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    ensure_heif_registered()
    preview = preview_image_format_swapper(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid conversion inputs.")

    files = [Path(p) for p in preview.resolved_inputs]
    out_dir = Path(preview.output_paths[0])
    target_format = str(params.get("target_format") or "jpg").lower()
    ext = "jpg" if target_format == "jpeg" else target_format
    pil_fmt = "JPEG" if ext == "jpg" else ext.upper()
    quality = max(10, min(100, int(params.get("quality") or 90)))
    overwrite = bool(params.get("overwrite", False))

    out_dir.mkdir(parents=True, exist_ok=True)
    total = len(files)
    converted = 0

    ctx.log(f"Batch-converting {total} images to {pil_fmt} in {out_dir} ...")
    ctx.progress(0, total, "Starting image format conversion...", percent=3.0)

    for idx, src in enumerate(files, start=1):
        target = out_dir / f"{src.stem}.{ext}"
        if target.resolve(strict=False) == src.resolve(strict=False):
            target = out_dir / f"{src.stem}_converted.{ext}"

        with Image.open(src) as raw_img:
            img = ImageOps.exif_transpose(raw_img)
            if pil_fmt == "JPEG":
                if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                    bg = Image.new("RGB", img.size, (255, 255, 255))
                    rgba = img.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[-1])
                    img = bg
                elif img.mode != "RGB":
                    img = img.convert("RGB")
            elif pil_fmt == "WEBP" and img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA")

            def _save(tmp: Path, im: Image.Image = img) -> None:
                save_kwargs: dict[str, Any] = {}
                if pil_fmt in ("JPEG", "WEBP"):
                    save_kwargs["quality"] = quality
                if pil_fmt == "JPEG":
                    save_kwargs["optimize"] = True
                im.save(tmp, format=pil_fmt, **save_kwargs)

            atomic_write_file(target, _save, overwrite=overwrite)

        converted += 1
        ctx.log(f"[{idx}/{total}] {src.name} -> {target.name}")
        ctx.progress(idx, total, f"Converted {src.name}", percent=5.0 + (idx / total) * 92.0)

    summary = f"Converted {converted} images to .{ext.upper()} in {out_dir.name}/"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(out_dir)],
        summary=summary,
        metrics={"converted_count": converted, "format": ext},
    )


registry.register(
    ToolSpec(
        id="image_format_swapper",
        title="Image Format Swapper",
        section="converters",
        description="Batch-convert .webp, .heic, .avif, .png, and .jpg images using Pillow + pillow-heif into a new output folder.",
        icon="RefreshCw",
        inputs=[
            ToolInputField(
                name="inputs",
                label="Input Images or Folder",
                type="files_or_folders",
                required=True,
                accept=["webp", "heic", "heif", "avif", "png", "jpg", "jpeg", "bmp", "tiff"],
            ),
            ToolInputField(
                name="target_format",
                label="Target Format",
                type="select",
                required=True,
                default="jpg",
                options=[
                    SelectOption(label="JPG (.jpg)", value="jpg"),
                    SelectOption(label="PNG (.png)", value="png"),
                    SelectOption(label="WebP (.webp)", value="webp"),
                ],
            ),
            ToolInputField(
                name="quality",
                label="Compression Quality (JPG / WebP)",
                type="integer",
                required=False,
                default=90,
                min_value=10,
                max_value=100,
                description="Higher values preserve more detail (10-100).",
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to converted_<format>/ beside inputs",
            ),
        ],
        preview_output=preview_image_format_swapper,
        runner=run_image_format_swapper,
    )
)
