from __future__ import annotations

import io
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
    format_size,
)


def _resolve_output_dir(first_input: Path, raw_dir: object) -> Path:
    cleaned = clean_path(raw_dir)
    if cleaned:
        return Path(cleaned)
    base = first_input if first_input.is_dir() else first_input.parent
    return base / "resized_compressed"


def _encode_to_target_kb(
    img: Image.Image,
    pil_fmt: str,
    target_kb: int,
    initial_quality: int,
) -> tuple[bytes, int]:
    """Binary-search JPEG/WebP quality (and progressively downscale if needed) to fit <= target_kb."""
    target_bytes = target_kb * 1024

    def _encode(im: Image.Image, q: int) -> bytes:
        buf = io.BytesIO()
        kwargs: dict[str, Any] = {"quality": q}
        if pil_fmt == "JPEG":
            kwargs["optimize"] = True
        im.save(buf, format=pil_fmt, **kwargs)
        return buf.getvalue()

    # Fast check at initial quality
    first = _encode(img, initial_quality)
    if len(first) <= target_bytes:
        return first, initial_quality

    current_img = img
    for _scale_attempt in range(5):
        lo, hi = 12, initial_quality
        best_bytes: bytes | None = None
        best_q = lo

        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = _encode(current_img, mid)
            if len(candidate) <= target_bytes:
                best_bytes = candidate
                best_q = mid
                lo = mid + 1
            else:
                hi = mid - 1

        if best_bytes is not None:
            return best_bytes, best_q

        # Still larger than target even at quality 12 -> scale down 80% and retry
        w, h = current_img.size
        if max(w, h) <= 320:
            return _encode(current_img, 12), 12
        current_img = current_img.resize(
            (max(1, int(w * 0.8)), max(1, int(h * 0.8))),
            Image.Resampling.LANCZOS,
        )

    return _encode(current_img, 12), 12


def preview_image_resizer_compressor(params: dict[str, Any]) -> PreviewResult:
    raw_inputs = params.get("inputs") or []
    overwrite = bool(params.get("overwrite", False))

    if not raw_inputs:
        return PreviewResult(valid=False, errors=["Add images or a folder of images."])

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
        return PreviewResult(valid=False, errors=errors or ["Input paths do not exist."])

    out_dir = _resolve_output_dir(first_valid, params.get("output_dir"))
    fmt = str(params.get("output_format") or "jpg").lower()
    ext = "jpg" if fmt == "jpeg" else fmt
    existing = [str(out_dir / f"{f.stem}.{ext}") for f in files if (out_dir / f"{f.stem}.{ext}").exists()]
    if existing and not overwrite:
        warnings.append(f"{len(existing)} output file(s) already exist in {out_dir.name}/.")

    max_w = params.get("max_width")
    max_h = params.get("max_height")
    target_kb = params.get("target_kb")
    desc_parts = []
    if max_w or max_h:
        desc_parts.append(f"max {max_w or 'auto'}x{max_h or 'auto'}px")
    if target_kb:
        desc_parts.append(f"<= {target_kb} KB")
    detail = f" ({', '.join(desc_parts)})" if desc_parts else ""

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
            f"Will process {len(files)} image{'s' if len(files) != 1 else ''}{detail} -> {out_dir.name}/"
            if valid
            else None
        ),
    )


def run_image_resizer_compressor(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    ensure_heif_registered()
    preview = preview_image_resizer_compressor(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid resize settings.")

    files = [Path(p) for p in preview.resolved_inputs]
    out_dir = Path(preview.output_paths[0])
    fmt = str(params.get("output_format") or "jpg").lower()
    ext = "jpg" if fmt == "jpeg" else fmt
    pil_fmt = "JPEG" if ext == "jpg" else ext.upper()
    max_w = int(params["max_width"]) if params.get("max_width") not in (None, "", 0) else None
    max_h = int(params["max_height"]) if params.get("max_height") not in (None, "", 0) else None
    target_kb = int(params["target_kb"]) if params.get("target_kb") not in (None, "", 0) else None
    quality = max(15, min(100, int(params.get("quality") or 85)))
    overwrite = bool(params.get("overwrite", False))

    out_dir.mkdir(parents=True, exist_ok=True)
    total = len(files)
    before_total = 0
    after_total = 0

    ctx.log(f"Resizing/compressing {total} image(s) as {pil_fmt} into {out_dir} ...")
    ctx.progress(0, total, "Starting batch optimization...", percent=3.0)

    for idx, src in enumerate(files, start=1):
        before_bytes = src.stat().st_size
        before_total += before_bytes
        target = out_dir / f"{src.stem}.{ext}"

        with Image.open(src) as raw_img:
            img = ImageOps.exif_transpose(raw_img)
            if max_w or max_h:
                bound_w = max_w or img.width
                bound_h = max_h or img.height
                if img.width > bound_w or img.height > bound_h:
                    img.thumbnail((bound_w, bound_h), Image.Resampling.LANCZOS)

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

            if target_kb and pil_fmt in ("JPEG", "WEBP"):
                data, used_q = _encode_to_target_kb(img, pil_fmt, target_kb, quality)
                atomic_write_file(target, lambda tmp, b=data: tmp.write_bytes(b), overwrite=overwrite)
                extra_log = f" (q={used_q})"
            else:
                def _save(tmp: Path, im: Image.Image = img) -> None:
                    kwargs: dict[str, Any] = {}
                    if pil_fmt in ("JPEG", "WEBP"):
                        kwargs["quality"] = quality
                    if pil_fmt == "JPEG":
                        kwargs["optimize"] = True
                    im.save(tmp, format=pil_fmt, **kwargs)

                atomic_write_file(target, _save, overwrite=overwrite)
                extra_log = ""

        after_bytes = target.stat().st_size
        after_total += after_bytes
        ctx.log(
            f"[{idx}/{total}] {src.name}: {format_size(before_bytes)} -> {format_size(after_bytes)}{extra_log}"
        )
        ctx.progress(idx, total, f"Optimized {src.name}", percent=5.0 + (idx / total) * 92.0)

    saved_pct = ((before_total - after_total) / before_total * 100.0) if before_total > 0 else 0.0
    summary = (
        f"Processed {total} images: {format_size(before_total)} -> {format_size(after_total)} "
        f"({saved_pct:.1f}% saved)"
    )
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(out_dir)],
        summary=summary,
        metrics={
            "images_processed": total,
            "before_bytes": before_total,
            "after_bytes": after_total,
            "saved_percent": round(saved_pct, 1),
        },
    )


registry.register(
    ToolSpec(
        id="image_resizer_compressor",
        title="Batch Resizer & Compressor",
        section="image_media",
        description="Resize batches by max width/height and/or binary-search JPEG/WebP quality to stay under a target KB ceiling.",
        icon="Scaling",
        inputs=[
            ToolInputField(
                name="inputs",
                label="Input Images or Folder",
                type="files_or_folders",
                required=True,
                accept=["jpg", "jpeg", "png", "webp", "heic", "avif", "bmp", "tiff"],
            ),
            ToolInputField(
                name="output_format",
                label="Output Format",
                type="select",
                required=True,
                default="jpg",
                options=[
                    SelectOption(label="JPEG (.jpg) — supports target KB", value="jpg"),
                    SelectOption(label="WebP (.webp) — supports target KB", value="webp"),
                    SelectOption(label="PNG (.png)", value="png"),
                ],
            ),
            ToolInputField(
                name="max_width",
                label="Max Width (px, Optional)",
                type="integer",
                required=False,
                placeholder="e.g. 1920 (blank = keep width)",
                min_value=32,
                max_value=20000,
            ),
            ToolInputField(
                name="max_height",
                label="Max Height (px, Optional)",
                type="integer",
                required=False,
                placeholder="e.g. 1080 (blank = keep height)",
                min_value=32,
                max_value=20000,
            ),
            ToolInputField(
                name="target_kb",
                label="Target Max Size in KB (Optional)",
                type="integer",
                required=False,
                placeholder="e.g. 250 (binary-searches JPEG/WebP quality)",
                min_value=10,
                max_value=50000,
            ),
            ToolInputField(
                name="quality",
                label="Starting Quality (15-100)",
                type="integer",
                required=False,
                default=85,
                min_value=15,
                max_value=100,
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to resized_compressed/ beside inputs",
            ),
        ],
        preview_output=preview_image_resizer_compressor,
        runner=run_image_resizer_compressor,
    )
)
