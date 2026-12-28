from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, open_image_any


def _find_perspective_coeffs(
    src_pts: list[tuple[float, float]], dst_pts: list[tuple[float, float]]
) -> list[float]:
    """Compute 8 perspective coefficients mapping dst -> src for Pillow Image.transform(PERSPECTIVE)."""
    matrix = []
    rhs = []
    for (sx, sy), (dx, dy) in zip(src_pts, dst_pts):
        matrix.append([dx, dy, 1.0, 0.0, 0.0, 0.0, -sx * dx, -sx * dy])
        matrix.append([0.0, 0.0, 0.0, dx, dy, 1.0, -sy * dx, -sy * dy])
        rhs.append(sx)
        rhs.append(sy)
    a = np.array(matrix, dtype=np.float64)
    b = np.array(rhs, dtype=np.float64)
    res = np.linalg.solve(a, b)
    return [float(x) for x in res]


def _order_quad_points(pts: list[list[float]]) -> list[tuple[float, float]]:
    """Order 4 points as [top-left, top-right, bottom-right, bottom-left]."""
    arr = np.array(pts, dtype=np.float64)
    s = arr.sum(axis=1)
    diff = np.diff(arr, axis=1).reshape(-1)
    tl = arr[int(np.argmin(s))]
    br = arr[int(np.argmax(s))]
    tr = arr[int(np.argmin(diff))]
    bl = arr[int(np.argmax(diff))]
    return [(float(tl[0]), float(tl[1])), (float(tr[0]), float(tr[1])), (float(br[0]), float(br[1])), (float(bl[0]), float(bl[1]))]


def detect_card_corners_norm(img: Image.Image) -> list[list[float]]:
    """Auto-detect ID card 4 corners in normalized 0..1 coordinates using OpenCV, falling back to inset box."""
    default_quad = [[0.08, 0.12], [0.92, 0.12], [0.92, 0.88], [0.08, 0.88]]
    try:
        import cv2

        rgb = np.array(img.convert("RGB"))
        h, w = rgb.shape[:2]
        scale = min(1.0, 800.0 / max(w, h))
        small = cv2.resize(rgb, (int(w * scale), int(h * scale)))
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        edged = cv2.Canny(blurred, 50, 160)
        edged = cv2.dilate(edged, None, iterations=2)
        contours, _ = cv2.findContours(edged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contours = sorted(contours, key=cv2.contourArea, reverse=True)[:5]

        sh, sw = small.shape[:2]
        min_area = sw * sh * 0.12
        for cnt in contours:
            if cv2.contourArea(cnt) < min_area:
                continue
            peri = cv2.arcLength(cnt, True)
            approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
            if len(approx) == 4:
                pts = [[float(p[0][0]) / sw, float(p[0][1]) / sh] for p in approx]
                ordered = _order_quad_points(pts)
                return [[round(x, 4), round(y, 4)] for x, y in ordered]
    except Exception:  # noqa: BLE001
        pass
    return default_quad


def _parse_corners(raw: Any) -> list[list[float]] | None:
    if not raw:
        return None
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if isinstance(raw, list) and len(raw) == 4:
        try:
            return [[float(p[0]), float(p[1])] for p in raw]
        except (TypeError, ValueError, IndexError):
            return None
    return None


def _warp_card(img: Image.Image, corners_norm: list[list[float]] | None, out_w: int, out_h: int) -> Image.Image:
    rgb = img.convert("RGB")
    w, h = rgb.size
    quad = corners_norm if corners_norm else detect_card_corners_norm(rgb)
    src_px = [(max(0.0, min(1.0, x)) * w, max(0.0, min(1.0, y)) * h) for x, y in quad]
    ordered_src = _order_quad_points([[x, y] for x, y in src_px])
    dst_px = [(0.0, 0.0), (float(out_w), 0.0), (float(out_w), float(out_h)), (0.0, float(out_h))]
    coeffs = _find_perspective_coeffs(ordered_src, dst_px)
    return rgb.transform((out_w, out_h), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)


def _resolve_output(front_path: Path, fmt: str, raw_output: object) -> Path:
    ext = f".{fmt.lower().lstrip('.')}"
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ext else out.with_suffix(ext)
    return front_path.with_name(f"{front_path.stem}_id_scan{ext}")


def preview_id_card_scanner(params: dict[str, Any]) -> PreviewResult:
    raw_front = clean_path(params.get("front_path"))
    raw_back = clean_path(params.get("back_path"))
    fmt = str(params.get("output_format") or "pdf").lower()
    overwrite = bool(params.get("overwrite", False))

    if not raw_front:
        return PreviewResult(valid=False, errors=["Select the Front photo of your ID card."])

    front = Path(raw_front)
    if not front.is_file():
        return PreviewResult(valid=False, errors=[f"Front image not found: {front}"])

    errors: list[str] = []
    if raw_back and not Path(raw_back).is_file():
        errors.append(f"Back image not found: {raw_back}")

    output = _resolve_output(front, fmt, params.get("output_path"))
    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    sides = "Front + Back" if raw_back else "Front"
    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(front)] + ([raw_back] if raw_back else []),
        warnings=warnings,
        errors=errors,
        summary=f"Will perspective-warp {sides} ID card onto one clean A4 page -> {output.name}" if valid else None,
    )


def run_id_card_scanner(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_id_card_scanner(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid ID Card Scanner settings.")

    front_path = Path(clean_path(params.get("front_path")))
    raw_back = clean_path(params.get("back_path"))
    output = Path(preview.output_paths[0])
    fmt = str(params.get("output_format") or "pdf").lower()
    overwrite = bool(params.get("overwrite", False))

    # ISO/IEC 7810 ID-1 card aspect ratio: 85.60 x 53.98 mm (~1.586:1) at 300 DPI -> 1011 x 638 px
    card_w, card_h = 1011, 638
    a4_w, a4_h = 2480, 3508  # 300 DPI A4

    ctx.log(f"Perspective-warping front card ({front_path.name})...")
    ctx.progress(20, 100, "Warping front side...", percent=20.0)
    front_img = open_image_any(front_path)
    front_corners = _parse_corners(params.get("front_corners"))
    warped_front = _warp_card(front_img, front_corners, card_w, card_h)

    warped_back = None
    if raw_back:
        back_path = Path(raw_back)
        ctx.log(f"Perspective-warping back card ({back_path.name})...")
        ctx.progress(55, 100, "Warping back side...", percent=55.0)
        back_img = open_image_any(back_path)
        back_corners = _parse_corners(params.get("back_corners"))
        warped_back = _warp_card(back_img, back_corners, card_w, card_h)

    ctx.log("Placing warped card(s) neatly onto one clean 300 DPI A4 sheet...")
    ctx.progress(80, 100, "Assembling clean scan sheet...", percent=80.0)

    sheet = Image.new("RGB", (a4_w, a4_h), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)

    x_centered = (a4_w - card_w) // 2
    y_front = 550 if warped_back else (a4_h - card_h) // 2
    sheet.paste(warped_front, (x_centered, y_front))
    draw.rectangle([x_centered, y_front, x_centered + card_w, y_front + card_h], outline=(200, 200, 208), width=3)

    if warped_back is not None:
        y_back = y_front + card_h + 260
        sheet.paste(warped_back, (x_centered, y_back))
        draw.rectangle([x_centered, y_back, x_centered + card_w, y_back + card_h], outline=(200, 200, 208), width=3)

    def _save(tmp: Path) -> None:
        if fmt == "pdf":
            sheet.save(tmp, format="PDF", resolution=300.0)
        elif fmt == "png":
            sheet.save(tmp, format="PNG", dpi=(300, 300))
        else:
            sheet.save(tmp, format="JPEG", quality=94, dpi=(300, 300), optimize=True)

    atomic_write_file(output, _save, overwrite=overwrite)

    summary = f"Created clean ID scan sheet ({'Front + Back' if warped_back else 'Front'}) -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"sides": 2 if warped_back else 1, "output_size_bytes": output.stat().st_size},
    )


registry.register(
    ToolSpec(
        id="id_card_scanner",
        title="ID Card Scanner",
        section="image_media",
        description="Auto-detect or interactively drag 4 corners to perspective-warp front & back ID card photos onto one clean printable A4 page.",
        icon="CreditCard",
        ui_mode="id_scanner",
        inputs=[
            ToolInputField(
                name="front_path",
                label="Front Side Photo",
                type="file",
                required=True,
                accept=["jpg", "jpeg", "png", "webp", "heic"],
            ),
            ToolInputField(
                name="back_path",
                label="Back Side Photo (Optional)",
                type="file",
                required=False,
                accept=["jpg", "jpeg", "png", "webp", "heic"],
            ),
            ToolInputField(
                name="output_format",
                label="Output Format",
                type="select",
                required=True,
                default="pdf",
                options=[
                    SelectOption(label="Printable A4 PDF (.pdf)", value="pdf"),
                    SelectOption(label="PNG Image (.png)", value="png"),
                    SelectOption(label="JPG Image (.jpg)", value="jpg"),
                ],
            ),
            ToolInputField(
                name="output_path",
                label="Output File Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf", "png", "jpg"],
                placeholder="Defaults to <name>_id_scan.pdf beside Front photo",
            ),
        ],
        preview_output=preview_id_card_scanner,
        runner=run_id_card_scanner,
    )
)
