from __future__ import annotations

import base64
import io
import time
import uuid
from pathlib import Path
from typing import Any

import mss
import pytesseract
from PIL import Image

from ..core.plugins import ensure_tessdata_models, get_binary_path
from ..jobs import JobContext
from ..models import ExternalDependency, PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import clean_path, open_image_any


# Short-lived in-memory cache of the most recent screen captures (keeps at most 3 captures)
_SCREEN_CACHE: dict[str, bytes] = {}
_SCREEN_ORDER: list[str] = []


def capture_screen_png(delay_seconds: float = 0.0, monitor_index: int = 1) -> tuple[str, int, int, str]:
    if delay_seconds > 0:
        time.sleep(min(5.0, delay_seconds))
    with mss.MSS() as sct:
        monitors = sct.monitors
        idx = monitor_index if 1 <= monitor_index < len(monitors) else 1
        raw = sct.grab(monitors[idx])
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    cid = uuid.uuid4().hex[:10]
    _SCREEN_CACHE[cid] = png_bytes
    _SCREEN_ORDER.append(cid)
    while len(_SCREEN_ORDER) > 3:
        old = _SCREEN_ORDER.pop(0)
        _SCREEN_CACHE.pop(old, None)

    # Lightweight JPEG preview for UI snipping canvas
    preview_im = img.copy()
    preview_im.thumbnail((1600, 1000), Image.Resampling.LANCZOS)
    pbuf = io.BytesIO()
    preview_im.save(pbuf, format="JPEG", quality=82)
    data_url = "data:image/jpeg;base64," + base64.b64encode(pbuf.getvalue()).decode("ascii")
    return cid, img.width, img.height, data_url


def preview_screen_region_ocr(params: dict[str, Any]) -> PreviewResult:
    errors: list[str] = []
    if not get_binary_path("tesseract"):
        errors.append("Tesseract OCR plugin is not installed. Click Install Tesseract above.")

    capture_id = str(params.get("capture_id") or "").strip()
    fallback_img = clean_path(params.get("image_path"))
    if not capture_id and not fallback_img:
        errors.append("Click 'Capture Screen' below (or choose an image) and drag a box over the text to OCR.")
    elif capture_id and capture_id not in _SCREEN_CACHE and not fallback_img:
        errors.append("Screen capture expired — click 'Capture Screen' again.")

    lang = str(params.get("languages") or "eng+ara")
    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[],
        errors=errors,
        summary=f"Ready to OCR selected screen region ({lang}) and copy text to clipboard" if valid else None,
    )


def run_screen_region_ocr(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_screen_region_ocr(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Screen-Region OCR settings.")

    tess_exe = get_binary_path("tesseract")
    if not tess_exe:
        raise RuntimeError("Tesseract OCR is not installed.")

    capture_id = str(params.get("capture_id") or "").strip()
    fallback_img = clean_path(params.get("image_path"))
    lang_spec = str(params.get("languages") or "eng+ara")

    if capture_id and capture_id in _SCREEN_CACHE:
        img = Image.open(io.BytesIO(_SCREEN_CACHE[capture_id])).convert("RGB")
    elif fallback_img:
        img = open_image_any(Path(fallback_img)).convert("RGB")
    else:
        raise ValueError("No captured screen image available.")

    region = params.get("region")
    if isinstance(region, dict):
        w, h = img.size
        x0 = max(0, min(w - 1, int(round((float(region.get("x_pct", 0)) / 100.0) * w))))
        y0 = max(0, min(h - 1, int(round((float(region.get("y_pct", 0)) / 100.0) * h))))
        x1 = max(x0 + 1, min(w, int(round(((float(region.get("x_pct", 0)) + float(region.get("w_pct", 100))) / 100.0) * w))))
        y1 = max(y0 + 1, min(h, int(round(((float(region.get("y_pct", 0)) + float(region.get("h_pct", 100))) / 100.0) * h))))
        img = img.crop((x0, y0, x1, y1))

    # Upscale tiny snips 2x for crisper OCR accuracy
    if img.width < 600:
        img = img.resize((img.width * 2, img.height * 2), Image.Resampling.LANCZOS)

    langs = [l.strip() for l in lang_spec.split("+") if l.strip()]
    ctx.log(f"Ensuring Tesseract language models ({', '.join(langs)})...")
    tessdata_dir = ensure_tessdata_models(langs, ctx)

    pytesseract.pytesseract.tesseract_cmd = tess_exe
    tess_config = f'--tessdata-dir "{tessdata_dir}"'
    ctx.log(f"Running OCR ({lang_spec}) on {img.width}x{img.height}px region...")
    ctx.progress(45, 100, "Recognizing text...", percent=45.0)

    extracted = pytesseract.image_to_string(img, lang=lang_spec, config=tess_config).strip()
    ctx.log("Extracted text:", level="info")
    ctx.log(extracted or "(No text detected in selected region)", level="success")

    summary = f"Extracted {len(extracted)} character(s) from screen region"
    return ToolResult(
        output_paths=[],
        summary=summary,
        metrics={"extracted_text": extracted, "char_count": len(extracted)},
    )


registry.register(
    ToolSpec(
        id="screen_region_ocr",
        title="Screen-Region OCR (Snip to Clipboard)",
        section="text_utilities",
        description="Capture your screen with mss, drag a region over any text (English + Arabic), run on-demand Tesseract OCR, and copy straight to clipboard.",
        icon="Scan",
        ui_mode="screen_ocr",
        supports_overwrite_prompt=False,
        non_destructive_note="Captures screen in memory only — never writes files unless you save manually.",
        dependencies=[
            ExternalDependency(
                id="tesseract",
                name="Tesseract OCR (English + Arabic)",
                binary="tesseract",
                required=True,
                approx_size_mb=55,
            )
        ],
        inputs=[
            ToolInputField(
                name="languages",
                label="OCR Language(s)",
                type="select",
                required=True,
                default="eng+ara",
                options=[
                    SelectOption(label="English + Arabic (eng+ara)", value="eng+ara"),
                    SelectOption(label="English Only (eng)", value="eng"),
                    SelectOption(label="Arabic Only (ara)", value="ara"),
                ],
            ),
            ToolInputField(
                name="image_path",
                label="Or Pick Existing Screenshot File (Optional)",
                type="file",
                required=False,
                accept=["png", "jpg", "jpeg", "webp", "bmp"],
            ),
        ],
        preview_output=preview_screen_region_ocr,
        runner=run_screen_region_ocr,
    )
)
