from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import ExifTags, Image, ImageOps

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import (
    IMAGE_EXTENSIONS,
    atomic_write_file,
    clean_path,
    collect_files,
    ensure_heif_registered,
)


def _resolve_output_dir(first_input: Path, raw_dir: object) -> Path:
    cleaned = clean_path(raw_dir)
    if cleaned:
        return Path(cleaned)
    base = first_input if first_input.is_dir() else first_input.parent
    return base / "exif_stripped"


def _summarize_exif(img: Image.Image) -> tuple[int, bool, list[str]]:
    exif = img.getexif()
    if not exif:
        return 0, False, []
    tag_count = len(exif)
    has_gps = 34853 in exif  # GPSInfo IFD tag
    highlights: list[str] = []
    for tag_id, value in exif.items():
        name = ExifTags.TAGS.get(tag_id, str(tag_id))
        if name in ("Make", "Model", "DateTime", "DateTimeOriginal", "Software"):
            highlights.append(f"{name}={str(value)[:40]}")
    return tag_count, has_gps, highlights


def preview_exif_stripper(params: dict[str, Any]) -> PreviewResult:
    raw_inputs = params.get("inputs") or []
    overwrite = bool(params.get("overwrite", False))

    if not raw_inputs:
        return PreviewResult(valid=False, errors=["Add images or a folder of images to strip EXIF metadata."])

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

    out_dir = _resolve_output_dir(first_valid, params.get("output_dir"))
    existing = [str(out_dir / f.name) for f in files if (out_dir / f.name).exists()]
    if existing and not overwrite:
        warnings.append(f"{len(existing)} clean image(s) already exist in {out_dir.name}/.")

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
            f"Will strip EXIF/GPS metadata from {len(files)} image{'s' if len(files) != 1 else ''} into {out_dir.name}/"
            if valid
            else None
        ),
    )


def run_exif_stripper(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    ensure_heif_registered()
    preview = preview_exif_stripper(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid EXIF stripper inputs.")

    files = [Path(p) for p in preview.resolved_inputs]
    out_dir = Path(preview.output_paths[0])
    log_summary = bool(params.get("log_metadata_summary", True))
    overwrite = bool(params.get("overwrite", False))

    out_dir.mkdir(parents=True, exist_ok=True)
    total = len(files)
    total_tags_stripped = 0
    gps_files_cleaned = 0

    ctx.log(f"Stripping EXIF/GPS metadata from {total} image(s) into {out_dir} ...")
    ctx.progress(0, total, "Starting EXIF cleanup...", percent=3.0)

    for idx, src in enumerate(files, start=1):
        with Image.open(src) as raw_img:
            tag_count, has_gps, highlights = _summarize_exif(raw_img)
            total_tags_stripped += tag_count
            if has_gps:
                gps_files_cleaned += 1

            # Apply orientation BEFORE dropping EXIF orientation tag so photos stay upright
            oriented = ImageOps.exif_transpose(raw_img)

            # Copy pure pixel buffer into a brand new Image with zero metadata/EXIF/info
            clean_img = Image.new(oriented.mode, oriented.size)
            clean_img.paste(oriented)

            ext = src.suffix.lower()
            if ext in (".jpg", ".jpeg", ".heic", ".heif", ".avif"):
                out_name = f"{src.stem}.jpg" if ext in (".heic", ".heif", ".avif") else src.name
                save_fmt = "JPEG"
                if clean_img.mode != "RGB":
                    clean_img = clean_img.convert("RGB")
            elif ext == ".webp":
                out_name = src.name
                save_fmt = "WEBP"
            else:
                out_name = f"{src.stem}.png" if ext not in (".png", ".bmp") else src.name
                save_fmt = "PNG"

            target = out_dir / out_name

            def _save(tmp: Path, im: Image.Image = clean_img, fmt: str = save_fmt) -> None:
                if fmt == "JPEG":
                    im.save(tmp, format="JPEG", quality=94, optimize=True)
                elif fmt == "WEBP":
                    im.save(tmp, format="WEBP", quality=94)
                else:
                    im.save(tmp, format="PNG")

            atomic_write_file(target, _save, overwrite=overwrite)

        if log_summary:
            gps_note = " [GPS REMOVED]" if has_gps else ""
            hl = f" ({', '.join(highlights)})" if highlights else ""
            ctx.log(
                f"[{idx}/{total}] {src.name} -> {target.name}: stripped {tag_count} EXIF tag(s){gps_note}{hl}"
            )
        ctx.progress(idx, total, f"Cleaned {src.name}", percent=5.0 + (idx / total) * 92.0)

    summary = (
        f"Stripped {total_tags_stripped} EXIF tag(s) across {total} images "
        f"({gps_files_cleaned} with GPS removed) -> {out_dir.name}/"
    )
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(out_dir)],
        summary=summary,
        metrics={
            "images_cleaned": total,
            "exif_tags_removed": total_tags_stripped,
            "gps_files_cleaned": gps_files_cleaned,
        },
    )


registry.register(
    ToolSpec(
        id="exif_stripper",
        title="Metadata (EXIF) Stripper",
        section="image_media",
        description="Copy pure pixel data into fresh images with all EXIF, camera, and GPS tags completely removed.",
        icon="ShieldOff",
        inputs=[
            ToolInputField(
                name="inputs",
                label="Input Images or Folder",
                type="files_or_folders",
                required=True,
                accept=["jpg", "jpeg", "png", "webp", "heic", "avif", "tiff"],
            ),
            ToolInputField(
                name="log_metadata_summary",
                label="Log Stripped Metadata Summary",
                type="boolean",
                required=False,
                default=True,
                description="Show camera, date, and GPS tag counts stripped from each image.",
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to exif_stripped/ beside inputs",
            ),
        ],
        preview_output=preview_exif_stripper,
        runner=run_exif_stripper,
    )
)
