from __future__ import annotations

import base64
import difflib
import io
from pathlib import Path
from typing import Any

import fitz
from PIL import Image, ImageChops

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def _resolve_output_dir(pdf_a: Path, raw_dir: object) -> Path:
    cleaned = clean_path(raw_dir)
    if cleaned:
        return Path(cleaned)
    return pdf_a.parent / f"{pdf_a.stem}_vs_diff"


def preview_pdf_compare(params: dict[str, Any]) -> PreviewResult:
    raw_a = clean_path(params.get("pdf_a"))
    raw_b = clean_path(params.get("pdf_b"))

    errors: list[str] = []
    if not raw_a:
        errors.append("Select the first (Original) PDF.")
    if not raw_b:
        errors.append("Select the second (Modified) PDF.")
    if errors:
        return PreviewResult(valid=False, errors=errors)

    path_a, path_b = Path(raw_a), Path(raw_b)
    for label, p in (("Original PDF", path_a), ("Modified PDF", path_b)):
        if not p.is_file() or p.suffix.lower() != ".pdf":
            errors.append(f"{label} is not a valid .pdf file.")

    if errors:
        return PreviewResult(valid=False, errors=errors)

    try:
        with fitz.open(str(path_a)) as da, fitz.open(str(path_b)) as db:
            if da.is_encrypted or db.is_encrypted:
                return PreviewResult(valid=False, errors=["Unlock encrypted PDFs before comparing."])
            pages_a, pages_b = len(da), len(db)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDFs: {exc}"])

    out_dir = _resolve_output_dir(path_a, params.get("output_dir"))
    return PreviewResult(
        valid=True,
        output_paths=[str(out_dir)],
        resolved_inputs=[str(path_a), str(path_b)],
        summary=f"Ready to compare {path_a.name} ({pages_a}p) vs {path_b.name} ({pages_b}p) -> {out_dir.name}/",
    )


def _render_visual_diff(page_a: fitz.Page | None, page_b: fitz.Page | None, dpi: int) -> tuple[Image.Image, float]:
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)

    def _to_pil(page: fitz.Page | None, fallback_size: tuple[int, int]) -> Image.Image:
        if page is None:
            return Image.new("RGB", fallback_size, (255, 255, 255))
        pix = page.get_pixmap(matrix=mat, alpha=False)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    im_a = _to_pil(page_a, (600, 800))
    im_b = _to_pil(page_b, im_a.size)

    w = max(im_a.width, im_b.width)
    h = max(im_a.height, im_b.height)
    canvas_a = Image.new("RGB", (w, h), (255, 255, 255))
    canvas_b = Image.new("RGB", (w, h), (255, 255, 255))
    canvas_a.paste(im_a, (0, 0))
    canvas_b.paste(im_b, (0, 0))

    diff = ImageChops.difference(canvas_a, canvas_b).convert("L")
    # Count pixels with non-trivial difference (> 15)
    mask = diff.point(lambda v: 255 if v > 15 else 0)
    hist = mask.histogram()
    changed_pixels = hist[255] if len(hist) > 255 else 0
    changed_pct = (changed_pixels / max(w * h, 1)) * 100.0

    # Highlight diff overlay on faded copy of B
    overlay = canvas_b.copy()
    red_layer = Image.new("RGB", (w, h), (239, 68, 68))
    overlay.paste(red_layer, mask=mask)

    # Compose side-by-side: [Original | Diff Highlight | Modified]
    gap = 12
    combined = Image.new("RGB", (w * 3 + gap * 2, h), (24, 24, 27))
    combined.paste(canvas_a, (0, 0))
    combined.paste(overlay, (w + gap, 0))
    combined.paste(canvas_b, (w * 2 + gap * 2, 0))
    return combined, round(changed_pct, 3)


def run_pdf_compare(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_compare(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid PDF Compare settings.")

    path_a = Path(clean_path(params.get("pdf_a")))
    path_b = Path(clean_path(params.get("pdf_b")))
    out_dir = Path(preview.output_paths[0])
    mode = str(params.get("compare_mode") or "both")
    dpi = max(72, min(200, int(params.get("dpi") or 110)))
    overwrite = bool(params.get("overwrite", True))

    out_dir.mkdir(parents=True, exist_ok=True)
    text_diffs: list[str] = []
    visual_previews: list[dict[str, Any]] = []
    changed_pages = 0

    with fitz.open(str(path_a)) as doc_a, fitz.open(str(path_b)) as doc_b:
        max_pages = max(len(doc_a), len(doc_b))
        ctx.log(f"Comparing {path_a.name} ({len(doc_a)}p) vs {path_b.name} ({len(doc_b)}p)...")

        for idx in range(max_pages):
            page_num = idx + 1
            pa = doc_a[idx] if idx < len(doc_a) else None
            pb = doc_b[idx] if idx < len(doc_b) else None
            page_changed = False

            if mode in ("text", "both"):
                ta = (pa.get_text("text") if pa else "").splitlines()
                tb = (pb.get_text("text") if pb else "").splitlines()
                diff_lines = list(
                    difflib.unified_diff(
                        ta,
                        tb,
                        fromfile=f"{path_a.name} (p.{page_num})",
                        tofile=f"{path_b.name} (p.{page_num})",
                        lineterm="",
                    )
                )
                if diff_lines:
                    page_changed = True
                    text_diffs.extend(diff_lines)
                    text_diffs.append("")

            if mode in ("visual", "both"):
                comp_img, pct = _render_visual_diff(pa, pb, dpi=dpi)
                if pct > 0:
                    page_changed = True
                img_out = out_dir / f"diff_page_{page_num:03d}.png"
                atomic_write_file(img_out, lambda tmp, im=comp_img: im.save(tmp, format="PNG"), overwrite=overwrite)

                # Attach lightweight JPEG preview for first 8 pages
                if len(visual_previews) < 8:
                    thumb = comp_img.copy()
                    thumb.thumbnail((1100, 500), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    thumb.save(buf, format="JPEG", quality=78)
                    visual_previews.append(
                        {
                            "page": page_num,
                            "changed_percent": pct,
                            "image_path": str(img_out),
                            "data_url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"),
                        }
                    )

            if page_changed:
                changed_pages += 1
            ctx.log(f"[{page_num}/{max_pages}] Page {page_num}: {'CHANGED' if page_changed else 'identical'}")
            ctx.progress(page_num, max_pages, f"Compared page {page_num}/{max_pages}", percent=8 + (page_num / max(max_pages, 1)) * 84)

    diff_txt_path = out_dir / "text_diff.txt"
    diff_text = "\n".join(text_diffs).strip() or "No text differences detected."
    if mode in ("text", "both"):
        atomic_write_file(
            diff_txt_path,
            lambda tmp: tmp.write_text(diff_text, encoding="utf-8"),
            overwrite=overwrite,
        )

    summary = f"Compared {max_pages} page(s): {changed_pages} page(s) differed -> {out_dir.name}/"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(out_dir)],
        summary=summary,
        metrics={
            "pages_compared": max_pages,
            "changed_pages": changed_pages,
            "text_diff": diff_text[:12000],
            "visual_diffs": visual_previews,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_compare",
        title="Compare PDFs",
        section="pdf_lifehacks",
        description="Compare two PDF documents with unified text diffs (difflib) and red-highlighted side-by-side visual pixel diff sheets.",
        icon="GitCompare",
        ui_mode="pdf_compare",
        inputs=[
            ToolInputField(
                name="pdf_a",
                label="Original PDF (Version A)",
                type="file",
                required=True,
                accept=["pdf"],
                inspector="pdf_info",
            ),
            ToolInputField(
                name="pdf_b",
                label="Modified PDF (Version B)",
                type="file",
                required=True,
                accept=["pdf"],
                inspector="pdf_info",
            ),
            ToolInputField(
                name="compare_mode",
                label="Comparison Mode",
                type="select",
                required=True,
                default="both",
                options=[
                    SelectOption(label="Both Text & Visual Pixel Diff", value="both"),
                    SelectOption(label="Text Diff Only (Unified Diff)", value="text"),
                    SelectOption(label="Visual Highlighted Pixel Diff Only", value="visual"),
                ],
            ),
            ToolInputField(
                name="dpi",
                label="Visual Diff DPI",
                type="integer",
                required=False,
                default=110,
                min_value=72,
                max_value=200,
            ),
            ToolInputField(
                name="output_dir",
                label="Output Diff Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to <name>_vs_diff/ beside Original PDF",
            ),
        ],
        preview_output=preview_pdf_compare,
        runner=run_pdf_compare,
    )
)
