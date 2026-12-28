from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import fitz

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    h = (hex_color or "#111827").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (0.07, 0.09, 0.15)
    try:
        return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)
    except ValueError:
        return (0.07, 0.09, 0.15)


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return pdf_path.with_name(f"{pdf_path.stem}_annotated.pdf")


def _extract_annotations(params: dict[str, Any]) -> list[dict[str, Any]]:
    raw = params.get("annotations")
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = []
    if isinstance(raw, list) and len(raw) > 0:
        return [item for item in raw if isinstance(item, dict) and str(item.get("text") or "").strip()]

    # Fallback to single coordinate note fields
    text = str(params.get("text") or "").strip()
    if not text:
        return []
    return [
        {
            "page": int(params.get("page_number") or 1),
            "x_pct": float(params.get("x_percent") if params.get("x_percent") not in (None, "") else 12),
            "y_pct": float(params.get("y_percent") if params.get("y_percent") not in (None, "") else 12),
            "width_pct": float(params.get("box_width_percent") or 40),
            "text": text,
            "font_size": float(params.get("font_size") or 14),
            "color": str(params.get("color") or "#111827"),
        }
    ]


def preview_pdf_add_text(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PreviewResult(valid=False, errors=["PDF is encrypted. Unlock it first."])
            total_pages = len(doc)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    notes = _extract_annotations(params)
    errors: list[str] = []
    if not notes:
        errors.append("Enter text or click on the visual page preview to place at least one text note.")
    for n in notes:
        p = int(n.get("page") or 1)
        if p < 1 or p > total_pages:
            errors.append(f"Target page {p} is out of bounds (1-{total_pages}).")

    output = _resolve_output(pdf_path, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        errors.append("Output path cannot overwrite the original PDF.")

    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=errors,
        summary=f"Will place {len(notes)} text note(s) on {pdf_path.name} -> {output.name}"
        if valid
        else None,
    )


def run_pdf_add_text(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_add_text(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Add Text settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    notes = _extract_annotations(params)
    overwrite = bool(params.get("overwrite", False))

    with fitz.open(str(pdf_path)) as doc:
        ctx.log(f"Adding {len(notes)} text annotation(s) to {pdf_path.name}...")
        for idx, note in enumerate(notes, start=1):
            page_num = int(note.get("page") or 1)
            page = doc[page_num - 1]
            rect = page.rect
            x = (max(0.0, min(98.0, float(note.get("x_pct", 12)))) / 100.0) * rect.width
            y = (max(0.0, min(98.0, float(note.get("y_pct", 12)))) / 100.0) * rect.height
            box_w = (max(10.0, min(95.0, float(note.get("width_pct", 45)))) / 100.0) * rect.width
            font_size = max(7.0, min(96.0, float(note.get("font_size", 14))))
            color = _hex_to_rgb01(str(note.get("color") or "#111827"))
            text = str(note["text"])

            box = fitz.Rect(x, y, min(rect.width - 8, x + box_w), rect.height - 8)
            rc = page.insert_textbox(
                box,
                text,
                fontname="helv",
                fontsize=font_size,
                color=color,
                overlay=True,
            )
            if rc < 0:
                # Fallback if box was tight for multi-line text
                page.insert_text(
                    fitz.Point(x, y + font_size),
                    text,
                    fontname="helv",
                    fontsize=font_size,
                    color=color,
                    overlay=True,
                )

            ctx.log(f"[{idx}/{len(notes)}] Placed note on page {page_num} at ({x:.0f}, {y:.0f} pt)")
            ctx.progress(idx, len(notes), f"Added note {idx}/{len(notes)}", percent=15 + (idx / len(notes)) * 75)

        atomic_write_file(output, lambda tmp: doc.save(str(tmp), deflate=True), overwrite=overwrite)

    summary = f"Added {len(notes)} text box(es) -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"notes_added": len(notes), "output_size_bytes": output.stat().st_size},
    )


registry.register(
    ToolSpec(
        id="pdf_add_text",
        title="Add Text to PDF",
        section="pdf_lifehacks",
        description="Place custom text boxes or notes on specific PDF pages using coordinates or interactive click-to-place page preview.",
        icon="Type",
        ui_mode="pdf_annotator",
        inputs=[
            ToolInputField(
                name="pdf_path",
                label="Source PDF File",
                type="file",
                required=True,
                accept=["pdf"],
                inspector="pdf_info",
            ),
            ToolInputField(
                name="page_number",
                label="Target Page #",
                type="integer",
                required=True,
                default=1,
                min_value=1,
            ),
            ToolInputField(
                name="text",
                label="Text Content",
                type="textarea",
                required=False,
                placeholder="Type note text (click page preview below to position it)",
            ),
            ToolInputField(
                name="font_size",
                label="Font Size (pt)",
                type="integer",
                required=False,
                default=14,
                min_value=7,
                max_value=96,
            ),
            ToolInputField(
                name="color",
                label="Text Color",
                type="color",
                required=False,
                default="#111827",
            ),
            ToolInputField(
                name="x_percent",
                label="Horizontal Position (%)",
                type="number",
                required=False,
                default=12,
                min_value=0,
                max_value=95,
            ),
            ToolInputField(
                name="y_percent",
                label="Vertical Position (%)",
                type="number",
                required=False,
                default=12,
                min_value=0,
                max_value=95,
            ),
            ToolInputField(
                name="box_width_percent",
                label="Text Box Width (%)",
                type="number",
                required=False,
                default=45,
                min_value=10,
                max_value=95,
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_annotated.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_add_text,
        runner=run_pdf_add_text,
    )
)
