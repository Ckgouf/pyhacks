from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageColor, ImageOps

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


LAYOUT_GRIDS: dict[str, tuple[int, int]] = {
    "2x1": (2, 1),
    "1x2": (1, 2),
    "2x2": (2, 2),
    "3x1": (3, 1),
    "3x2": (3, 2),
    "2x3": (2, 3),
    "3x3": (3, 3),
}


def _resolve_grid(layout: str, count: int) -> tuple[int, int]:
    if layout in LAYOUT_GRIDS:
        return LAYOUT_GRIDS[layout]
    cols = math.ceil(math.sqrt(count))
    rows = math.ceil(count / cols)
    return cols, rows


def _resolve_output(first_input: Path, fmt: str, raw_output: object) -> Path:
    ext = f".{fmt.lower().lstrip('.')}"
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ext else out.with_suffix(ext)
    base = first_input if first_input.is_dir() else first_input.parent
    return base / f"collage{ext}"


def preview_image_collage(params: dict[str, Any]) -> PreviewResult:
    raw_inputs = params.get("inputs") or []
    layout = str(params.get("layout") or "auto")
    fmt = str(params.get("output_format") or "png").lower()
    overwrite = bool(params.get("overwrite", False))

    if not raw_inputs:
        return PreviewResult(valid=False, errors=["Add between 2 and 9 images for the collage."])

    files, warnings, errors = collect_files(
        raw_inputs, allowed_exts=IMAGE_EXTENSIONS, natural_sort=True
    )
    if len(files) < 2:
        errors.append("Select at least 2 images to create a grid collage.")
    elif len(files) > 9:
        errors.append(f"Collage supports up to 9 images (currently {len(files)} selected).")

    if not files:
        return PreviewResult(valid=False, errors=errors or ["No images selected."])

    cols, rows = _resolve_grid(layout, len(files))
    capacity = cols * rows
    if len(files) > capacity:
        warnings.append(
            f"Layout {cols}x{rows} holds {capacity} slots; only the first {capacity} images will be placed."
        )

    output = _resolve_output(files[0], fmt, params.get("output_path"))
    exists = output.exists()
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(f) for f in files],
        warnings=warnings,
        errors=errors,
        summary=(
            f"Will arrange {min(len(files), capacity)} images in a {cols}x{rows} grid -> {output.name}"
            if valid
            else None
        ),
    )


def run_image_collage(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    ensure_heif_registered()
    preview = preview_image_collage(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid collage settings.")

    files = [Path(p) for p in preview.resolved_inputs]
    output = Path(preview.output_paths[0])
    layout = str(params.get("layout") or "auto")
    cell_size = max(160, min(2000, int(params.get("cell_size") or 600)))
    spacing = max(0, min(120, int(params.get("spacing") if params.get("spacing") not in (None, "") else 16)))
    fit_mode = str(params.get("fit_mode") or "cover")
    bg_hex = str(params.get("background_color") or "#09090b")
    fmt = str(params.get("output_format") or "png").lower()
    overwrite = bool(params.get("overwrite", False))

    try:
        bg_rgb = ImageColor.getrgb(bg_hex)
    except ValueError:
        bg_rgb = (9, 9, 11)

    cols, rows = _resolve_grid(layout, len(files))
    placed_files = files[: cols * rows]

    canvas_w = cols * cell_size + (cols + 1) * spacing
    canvas_h = rows * cell_size + (rows + 1) * spacing
    ctx.log(
        f"Building {cols}x{rows} collage ({canvas_w}x{canvas_h}px, spacing={spacing}px, fit={fit_mode})..."
    )
    ctx.progress(5, 100, "Creating collage canvas...", percent=5.0)

    canvas = Image.new("RGB", (canvas_w, canvas_h), bg_rgb)

    for idx, img_path in enumerate(placed_files):
        row = idx // cols
        col = idx % cols
        x = spacing + col * (cell_size + spacing)
        y = spacing + row * (cell_size + spacing)

        with Image.open(img_path) as raw_img:
            img = ImageOps.exif_transpose(raw_img)
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                tile_bg = Image.new("RGB", img.size, bg_rgb)
                rgba = img.convert("RGBA")
                tile_bg.paste(rgba, mask=rgba.split()[-1])
                img = tile_bg
            elif img.mode != "RGB":
                img = img.convert("RGB")

            if fit_mode == "contain":
                tile = ImageOps.pad(img, (cell_size, cell_size), method=Image.Resampling.LANCZOS, color=bg_rgb)
            else:
                tile = ImageOps.fit(img, (cell_size, cell_size), method=Image.Resampling.LANCZOS)

            canvas.paste(tile, (x, y))

        ctx.log(f"[{idx + 1}/{len(placed_files)}] Placed {img_path.name} at row {row + 1}, col {col + 1}")
        ctx.progress(
            idx + 1,
            len(placed_files),
            f"Placed {img_path.name}",
            percent=10.0 + ((idx + 1) / len(placed_files)) * 75.0,
        )

    pil_fmt = "JPEG" if fmt in ("jpg", "jpeg") else "PNG"

    def _save(tmp: Path) -> None:
        if pil_fmt == "JPEG":
            canvas.save(tmp, format="JPEG", quality=93, optimize=True)
        else:
            canvas.save(tmp, format="PNG")

    atomic_write_file(output, _save, overwrite=overwrite)

    summary = f"Created {cols}x{rows} collage ({canvas_w}x{canvas_h}px) -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "grid": f"{cols}x{rows}",
            "width": canvas_w,
            "height": canvas_h,
            "images_used": len(placed_files),
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="image_collage",
        title="Image Grid / Collage Maker",
        section="image_media",
        description="Arrange 2 to 9 photos into a clean grid collage (2x1, 2x2, 3x3, etc.) with custom spacing and background color.",
        icon="LayoutGrid",
        inputs=[
            ToolInputField(
                name="inputs",
                label="Images (2 to 9 Photos)",
                type="files",
                required=True,
                accept=["jpg", "jpeg", "png", "webp", "heic", "avif", "bmp"],
                description="Add 2-9 images and reorder them to control grid placement.",
            ),
            ToolInputField(
                name="layout",
                label="Grid Layout",
                type="select",
                required=True,
                default="auto",
                options=[
                    SelectOption(label="Auto Grid (Fits Image Count)", value="auto"),
                    SelectOption(label="2 x 1 (Side by Side)", value="2x1"),
                    SelectOption(label="1 x 2 (Vertical Stack)", value="1x2"),
                    SelectOption(label="2 x 2 (4 Photos)", value="2x2"),
                    SelectOption(label="3 x 1 (Panoramic Strip)", value="3x1"),
                    SelectOption(label="3 x 2 (6 Photos)", value="3x2"),
                    SelectOption(label="2 x 3 (6 Portrait)", value="2x3"),
                    SelectOption(label="3 x 3 (9 Photos)", value="3x3"),
                ],
            ),
            ToolInputField(
                name="fit_mode",
                label="Photo Fit Mode",
                type="select",
                required=True,
                default="cover",
                options=[
                    SelectOption(label="Cover (Fill square neatly / crop)", value="cover"),
                    SelectOption(label="Contain (Preserve full photo)", value="contain"),
                ],
            ),
            ToolInputField(
                name="cell_size",
                label="Tile Size (px)",
                type="integer",
                required=False,
                default=600,
                min_value=160,
                max_value=2000,
            ),
            ToolInputField(
                name="spacing",
                label="Spacing / Border (px)",
                type="integer",
                required=False,
                default=16,
                min_value=0,
                max_value=120,
            ),
            ToolInputField(
                name="background_color",
                label="Background Color",
                type="color",
                required=False,
                default="#09090b",
            ),
            ToolInputField(
                name="output_format",
                label="Output Format",
                type="select",
                required=True,
                default="png",
                options=[
                    SelectOption(label="PNG (.png)", value="png"),
                    SelectOption(label="JPG (.jpg)", value="jpg"),
                ],
            ),
            ToolInputField(
                name="output_path",
                label="Output Collage Path (Optional)",
                type="save_file",
                required=False,
                accept=["png", "jpg"],
                placeholder="Defaults to collage.png beside the first image",
            ),
        ],
        preview_output=preview_image_collage,
        runner=run_image_collage,
    )
)
