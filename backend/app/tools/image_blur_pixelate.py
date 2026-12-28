from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, open_image_any


def _parse_regions(raw: Any) -> list[dict[str, float]]:
    if not raw:
        return []
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return []
    if not isinstance(raw, list):
        return []
    parsed: list[dict[str, float]] = []
    for item in raw:
        if isinstance(item, dict):
            parsed.append(
                {
                    "x_pct": float(item.get("x_pct", 0)),
                    "y_pct": float(item.get("y_pct", 0)),
                    "w_pct": float(item.get("w_pct", 0)),
                    "h_pct": float(item.get("h_pct", 0)),
                }
            )
    return [r for r in parsed if r["w_pct"] > 0.2 and r["h_pct"] > 0.2]


def _resolve_output(src: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        return Path(cleaned)
    ext = src.suffix.lower() if src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".png"
    return src.with_name(f"{src.stem}_redacted{ext}")


def preview_image_blur_pixelate(params: dict[str, Any]) -> PreviewResult:
    raw_img = clean_path(params.get("image_path"))
    regions = _parse_regions(params.get("regions"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_img:
        return PreviewResult(valid=False, errors=["Select an image or screenshot to blur/pixelate."])

    src = Path(raw_img)
    if not src.is_file():
        return PreviewResult(valid=False, errors=[f"Image file not found: {src}"])

    errors: list[str] = []
    if not regions:
        errors.append("Drag on the image preview below to select at least one region to blur or pixelate.")

    output = _resolve_output(src, params.get("output_path"))
    if output.resolve(strict=False) == src.resolve(strict=False):
        errors.append("Output path cannot overwrite the original image.")

    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    effect = str(params.get("effect") or "pixelate")
    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(src)],
        warnings=warnings,
        errors=errors,
        summary=f"Will {effect} {len(regions)} selected region(s) in {src.name} -> {output.name}" if valid else None,
    )


def run_image_blur_pixelate(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_image_blur_pixelate(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid blur/pixelate settings.")

    src = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    regions = _parse_regions(params.get("regions"))
    effect = str(params.get("effect") or "pixelate")
    strength = max(4, min(60, int(params.get("strength") or 18)))
    overwrite = bool(params.get("overwrite", False))

    ctx.log(f"Applying '{effect}' (strength={strength}) to {len(regions)} region(s) in {src.name}...")
    ctx.progress(20, 100, "Processing image regions...", percent=20.0)

    img = open_image_any(src)
    w, h = img.size

    for idx, reg in enumerate(regions, start=1):
        x0 = max(0, min(w - 1, int(round((reg["x_pct"] / 100.0) * w))))
        y0 = max(0, min(h - 1, int(round((reg["y_pct"] / 100.0) * h))))
        x1 = max(x0 + 1, min(w, int(round(((reg["x_pct"] + reg["w_pct"]) / 100.0) * w))))
        y1 = max(y0 + 1, min(h, int(round(((reg["y_pct"] + reg["h_pct"]) / 100.0) * h))))

        crop = img.crop((x0, y0, x1, y1))
        if effect == "gaussian_blur":
            processed = crop.filter(ImageFilter.GaussianBlur(radius=strength))
        else:
            cw, ch = crop.size
            block = max(2, strength)
            small_w = max(1, cw // block)
            small_h = max(1, ch // block)
            processed = crop.resize((small_w, small_h), Image.Resampling.BILINEAR).resize(
                (cw, ch), Image.Resampling.NEAREST
            )
        img.paste(processed, (x0, y0))
        ctx.log(f"[{idx}/{len(regions)}] Applied {effect} to box ({x0},{y0})-({x1},{y1})")
        ctx.progress(idx, len(regions), f"Processed region {idx}/{len(regions)}", percent=25 + (idx / len(regions)) * 65)

    ext = output.suffix.lower()
    if ext in (".jpg", ".jpeg") and img.mode != "RGB":
        img = img.convert("RGB")

    def _save(tmp: Path) -> None:
        if ext in (".jpg", ".jpeg"):
            img.save(tmp, format="JPEG", quality=93, optimize=True)
        elif ext == ".webp":
            img.save(tmp, format="WEBP", quality=92)
        else:
            img.save(tmp, format="PNG")

    atomic_write_file(output, _save, overwrite=overwrite)

    summary = f"Applied {effect} to {len(regions)} region(s) -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"regions_processed": len(regions), "effect": effect, "output_size_bytes": output.stat().st_size},
    )


registry.register(
    ToolSpec(
        id="image_blur_pixelate",
        title="Blur / Pixelate Regions",
        section="image_media",
        description="Drag-to-select rectangular regions on screenshots or photos to pixelate or Gaussian-blur faces and sensitive data.",
        icon="ShieldAlert",
        ui_mode="image_redactor",
        inputs=[
            ToolInputField(
                name="image_path",
                label="Source Image / Screenshot",
                type="file",
                required=True,
                accept=["png", "jpg", "jpeg", "webp", "bmp"],
            ),
            ToolInputField(
                name="effect",
                label="Redaction Effect",
                type="select",
                required=True,
                default="pixelate",
                options=[
                    SelectOption(label="Pixelate (Mosaic Blocks)", value="pixelate"),
                    SelectOption(label="Gaussian Blur", value="gaussian_blur"),
                ],
            ),
            ToolInputField(
                name="strength",
                label="Effect Strength (4-60)",
                type="integer",
                required=False,
                default=18,
                min_value=4,
                max_value=60,
            ),
            ToolInputField(
                name="output_path",
                label="Output Image Path (Optional)",
                type="save_file",
                required=False,
                accept=["png", "jpg", "webp"],
                placeholder="Defaults to <name>_redacted.<ext> beside the original",
            ),
        ],
        preview_output=preview_image_blur_pixelate,
        runner=run_image_blur_pixelate,
    )
)
