from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageOps

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, open_image_any


# Standard photo dimensions in millimeters (width_mm, height_mm)
PRESETS_MM: dict[str, tuple[float, float, str]] = {
    "35x45": (35.0, 45.0, "35x45 mm (EU / UK / Egypt / International Passport)"),
    "2x2in": (50.8, 50.8, "2x2 in (US / India Passport & Visa)"),
    "35x35": (35.0, 35.0, "35x35 mm (Square ID)"),
    "40x60": (40.0, 60.0, "40x60 mm (Large ID / Visa)"),
}

A4_MM = (210.0, 297.0)
PRINT_DPI = 300


def _mm_to_px(mm: float, dpi: int = PRINT_DPI) -> int:
    return max(1, int(round((mm / 25.4) * dpi)))


def _resolve_output(src: Path, preset: str, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() in (".jpg", ".jpeg", ".png", ".pdf") else out.with_suffix(".jpg")
    return src.with_name(f"{src.stem}_id_{preset}_A4.jpg")


def preview_id_passport_photo(params: dict[str, Any]) -> PreviewResult:
    raw_img = clean_path(params.get("image_path"))
    preset = str(params.get("preset") or "35x45")
    overwrite = bool(params.get("overwrite", False))

    if not raw_img:
        return PreviewResult(valid=False, errors=["Select a portrait photo."])

    src = Path(raw_img)
    if not src.is_file():
        return PreviewResult(valid=False, errors=[f"Image file not found: {src}"])

    output = _resolve_output(src, preset, params.get("output_path"))
    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    copies = int(params.get("copies") or 8)
    w_mm, h_mm, _label = PRESETS_MM.get(preset, PRESETS_MM["35x45"])
    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(src)],
        warnings=warnings,
        errors=[],
        summary=f"Will crop {src.name} to {w_mm:.0f}x{h_mm:.0f}mm and tile {copies} copies on a 300 DPI A4 print sheet -> {output.name}",
    )


def run_id_passport_photo(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_id_passport_photo(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid ID/Passport Photo settings.")

    src = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    preset = str(params.get("preset") or "35x45")
    copies = max(1, min(24, int(params.get("copies") or 8)))
    crop_anchor = str(params.get("crop_anchor") or "top_center")
    draw_guides = bool(params.get("draw_cut_guides", True))
    overwrite = bool(params.get("overwrite", False))

    w_mm, h_mm, _label = PRESETS_MM.get(preset, PRESETS_MM["35x45"])
    tile_w = _mm_to_px(w_mm)
    tile_h = _mm_to_px(h_mm)
    a4_w = _mm_to_px(A4_MM[0])
    a4_h = _mm_to_px(A4_MM[1])
    margin_px = _mm_to_px(10.0)
    gap_px = _mm_to_px(4.0)

    ctx.log(f"Cropping {src.name} to {w_mm:.0f}x{h_mm:.0f}mm ({tile_w}x{tile_h}px at 300 DPI)...")
    ctx.progress(20, 100, "Cropping portrait photo...", percent=20.0)

    im = open_image_any(src)
    if im.mode != "RGB":
        if im.mode in ("RGBA", "LA"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")

    centering = (0.5, 0.25) if crop_anchor == "top_center" else (0.5, 0.5)
    cropped = ImageOps.fit(
        im,
        (tile_w, tile_h),
        method=Image.Resampling.LANCZOS,
        centering=centering,
    )

    cols = max(1, (a4_w - 2 * margin_px + gap_px) // (tile_w + gap_px))
    rows = max(1, (a4_h - 2 * margin_px + gap_px) // (tile_h + gap_px))
    max_capacity = cols * rows
    actual_copies = min(copies, max_capacity)

    ctx.log(f"Tiling {actual_copies} copies onto 300 DPI A4 sheet ({a4_w}x{a4_h}px, grid {cols}x{rows})...")
    ctx.progress(65, 100, "Composing A4 print sheet...", percent=65.0)

    sheet = Image.new("RGB", (a4_w, a4_h), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)

    for idx in range(actual_copies):
        r = idx // cols
        c = idx % cols
        x = margin_px + c * (tile_w + gap_px)
        y = margin_px + r * (tile_h + gap_px)
        sheet.paste(cropped, (x, y))
        if draw_guides:
            draw.rectangle([x, y, x + tile_w - 1, y + tile_h - 1], outline=(185, 185, 195), width=2)

    def _save(tmp: Path) -> None:
        ext = output.suffix.lower()
        if ext == ".pdf":
            sheet.save(tmp, format="PDF", resolution=float(PRINT_DPI))
        elif ext == ".png":
            sheet.save(tmp, format="PNG", dpi=(PRINT_DPI, PRINT_DPI))
        else:
            sheet.save(tmp, format="JPEG", quality=95, dpi=(PRINT_DPI, PRINT_DPI), optimize=True)

    atomic_write_file(output, _save, overwrite=overwrite)

    summary = f"Created 300 DPI A4 sheet with {actual_copies} {w_mm:.0f}x{h_mm:.0f}mm photos -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "copies": actual_copies,
            "tile_px": f"{tile_w}x{tile_h}",
            "sheet_px": f"{a4_w}x{a4_h}",
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="id_passport_photo",
        title="ID / Passport Photo Maker",
        section="image_media",
        description="Crop a portrait to standard passport/ID ratios (35x45mm, 2x2in, etc.) and tile print-ready copies onto a 300 DPI A4 sheet.",
        icon="UserSquare2",
        inputs=[
            ToolInputField(
                name="image_path",
                label="Portrait Photo",
                type="file",
                required=True,
                accept=["jpg", "jpeg", "png", "webp", "heic", "bmp"],
            ),
            ToolInputField(
                name="preset",
                label="Standard Photo Size",
                type="select",
                required=True,
                default="35x45",
                options=[
                    SelectOption(label="35 x 45 mm (EU / UK / Egypt / International)", value="35x45"),
                    SelectOption(label="2 x 2 inch (US / India Passport & Visa)", value="2x2in"),
                    SelectOption(label="35 x 35 mm (Square ID)", value="35x35"),
                    SelectOption(label="40 x 60 mm (Large ID / Visa)", value="40x60"),
                ],
            ),
            ToolInputField(
                name="copies",
                label="Number of Copies on A4 Sheet",
                type="integer",
                required=True,
                default=8,
                min_value=1,
                max_value=24,
            ),
            ToolInputField(
                name="crop_anchor",
                label="Framing Alignment",
                type="select",
                required=True,
                default="top_center",
                options=[
                    SelectOption(label="Upper-Center (Keeps head & shoulders framed)", value="top_center"),
                    SelectOption(label="Dead Center", value="center"),
                ],
            ),
            ToolInputField(
                name="draw_cut_guides",
                label="Draw Light Cutting Border Guides",
                type="boolean",
                required=False,
                default=True,
            ),
            ToolInputField(
                name="output_path",
                label="Output Print Sheet Path (Optional)",
                type="save_file",
                required=False,
                accept=["jpg", "png", "pdf"],
                placeholder="Defaults to <name>_id_<preset>_A4.jpg beside the photo",
            ),
        ],
        preview_output=preview_id_passport_photo,
        runner=run_id_passport_photo,
    )
)
