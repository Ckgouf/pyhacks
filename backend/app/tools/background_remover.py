from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageColor

from ..core.plugins import get_u2net_model_path, resolve_plugin_status
from ..jobs import JobContext
from ..models import ExternalDependency, PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import (
    IMAGE_EXTENSIONS,
    atomic_write_file,
    clean_path,
    collect_files,
    open_image_any,
)


def _run_u2net_mask(session: ort.InferenceSession, img: Image.Image) -> Image.Image:
    """Run U2-Net ONNX saliency segmentation and return L-mode alpha matte matching original size."""
    orig_size = img.size
    rgb = img.convert("RGB").resize((320, 320), Image.Resampling.LANCZOS)
    arr = np.asarray(rgb, dtype=np.float32) / 255.0
    arr = arr / max(float(arr.max()), 1e-6)

    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    norm = (arr - mean) / std
    inp = np.transpose(norm, (2, 0, 1))[np.newaxis, :, :, :]

    input_name = session.get_inputs()[0].name
    outputs = session.run(None, {input_name: inp})
    pred = outputs[0][0, 0, :, :]
    p_min, p_max = float(pred.min()), float(pred.max())
    if p_max - p_min > 1e-6:
        pred = (pred - p_min) / (p_max - p_min)
    else:
        pred = np.zeros_like(pred)

    mask_u8 = (np.clip(pred, 0.0, 1.0) * 255.0).astype(np.uint8)
    mask_im = Image.fromarray(mask_u8, mode="L").resize(orig_size, Image.Resampling.LANCZOS)
    return mask_im


def _resolve_output_dir(first_input: Path, raw_dir: object) -> Path:
    cleaned = clean_path(raw_dir)
    if cleaned:
        return Path(cleaned)
    base = first_input if first_input.is_dir() else first_input.parent
    return base / "nobg_output"


def preview_background_remover(params: dict[str, Any]) -> PreviewResult:
    raw_inputs = params.get("inputs") or []
    overwrite = bool(params.get("overwrite", False))

    errors: list[str] = []
    status = resolve_plugin_status("rembg_u2net")
    if not status.installed:
        errors.append("u2net ONNX model (~176 MB) is not installed yet. Click Install above.")

    if not raw_inputs:
        return PreviewResult(valid=False, errors=["Add one or more images (or a folder) to remove backgrounds."] + errors)

    files, warnings, col_errors = collect_files(raw_inputs, allowed_exts=IMAGE_EXTENSIONS, natural_sort=True)
    errors.extend(col_errors)
    if not files and not col_errors:
        errors.append("No supported image files found.")
    if not files:
        return PreviewResult(valid=False, errors=errors, warnings=warnings)

    first_valid = Path(clean_path(raw_inputs[0] if isinstance(raw_inputs, list) else raw_inputs))
    out_dir = _resolve_output_dir(first_valid, params.get("output_dir"))
    existing = [str(out_dir / f"{f.stem}_nobg.png") for f in files if (out_dir / f"{f.stem}_nobg.png").exists()]
    if existing and not overwrite:
        warnings.append(f"{len(existing)} output PNG(s) already exist in {out_dir.name}/.")

    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(out_dir)],
        output_exists=len(existing) > 0,
        existing_paths=existing[:10],
        resolved_inputs=[str(f) for f in files],
        warnings=warnings,
        errors=errors,
        summary=f"Will remove backgrounds from {len(files)} image(s) -> {out_dir.name}/" if valid else None,
    )


def run_background_remover(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_background_remover(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Background Remover settings.")

    model_path = get_u2net_model_path()
    if not model_path.is_file():
        raise RuntimeError("u2net.onnx model is not installed. Install it via Settings -> Plugins.")

    files = [Path(p) for p in preview.resolved_inputs]
    out_dir = Path(preview.output_paths[0])
    bg_mode = str(params.get("background_mode") or "transparent")
    bg_hex = str(params.get("bg_color") or "#ffffff")
    overwrite = bool(params.get("overwrite", False))

    out_dir.mkdir(parents=True, exist_ok=True)
    ctx.log(f"Loading u2net ONNX model from {model_path.name} (CPU inference)...")
    ctx.progress(8, 100, "Loading u2net ONNX runtime...", percent=8.0)

    session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
    total = len(files)

    for idx, src in enumerate(files, start=1):
        ctx.log(f"[{idx}/{total}] Segmenting foreground for {src.name}...")
        img = open_image_any(src)
        mask = _run_u2net_mask(session, img)

        rgba = img.convert("RGBA")
        rgba.putalpha(mask)

        if bg_mode == "solid_color":
            try:
                rgb_col = ImageColor.getrgb(bg_hex)
            except ValueError:
                rgb_col = (255, 255, 255)
            out_img = Image.new("RGB", rgba.size, rgb_col)
            out_img.paste(rgba, mask=mask)
        else:
            out_img = rgba

        target = out_dir / f"{src.stem}_nobg.png"
        atomic_write_file(target, lambda tmp, im=out_img: im.save(tmp, format="PNG"), overwrite=overwrite)
        ctx.progress(idx, total, f"Saved {target.name}", percent=12 + (idx / total) * 85)

    summary = f"Removed backgrounds from {total} image(s) -> {out_dir.name}/"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(out_dir)],
        summary=summary,
        metrics={"images_processed": total},
    )


registry.register(
    ToolSpec(
        id="background_remover",
        title="Background Remover (AI)",
        section="image_media",
        description="Remove photo backgrounds locally using the on-demand u2net ONNX neural model (~176 MB stored in AppData\\PyHacks\\models).",
        icon="Sparkles",
        dependencies=[
            ExternalDependency(
                id="rembg_u2net",
                name="Background Remover Model (u2net ONNX)",
                binary="u2net.onnx",
                required=True,
                approx_size_mb=176,
            )
        ],
        inputs=[
            ToolInputField(
                name="inputs",
                label="Input Image(s) or Folder",
                type="files_or_folders",
                required=True,
                accept=["jpg", "jpeg", "png", "webp", "heic", "bmp"],
            ),
            ToolInputField(
                name="background_mode",
                label="Background Output",
                type="select",
                required=True,
                default="transparent",
                options=[
                    SelectOption(label="Transparent PNG (Alpha Channel)", value="transparent"),
                    SelectOption(label="Replace with Solid Color (e.g. White ID BG)", value="solid_color"),
                ],
            ),
            ToolInputField(
                name="bg_color",
                label="Solid Background Color",
                type="color",
                required=False,
                default="#ffffff",
                visible_when={"background_mode": "solid_color"},
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to nobg_output/ beside inputs",
            ),
        ],
        preview_output=preview_background_remover,
        runner=run_background_remover,
    )
)
