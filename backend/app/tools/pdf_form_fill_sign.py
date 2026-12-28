from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import fitz

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return pdf_path.with_name(f"{pdf_path.stem}_signed.pdf")


def _parse_field_values(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def preview_pdf_form_fill_sign(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    sig_path_str = clean_path(params.get("signature_path"))
    field_values = _parse_field_values(params.get("field_values"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to fill or sign."])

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

    errors: list[str] = []
    warnings: list[str] = []

    if sig_path_str:
        sig_path = Path(sig_path_str)
        if not sig_path.is_file():
            errors.append(f"Signature image not found: {sig_path}")
        sig_page = int(params.get("signature_page") or 1)
        if not (1 <= sig_page <= total_pages):
            errors.append(f"Signature page {sig_page} is out of bounds (1-{total_pages}).")

    if not sig_path_str and not field_values:
        warnings.append("Fill at least one form field or select a PNG signature to stamp.")

    output = _resolve_output(pdf_path, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        errors.append("Output path cannot overwrite the original PDF.")

    exists = output.exists()
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    parts = []
    if field_values:
        parts.append(f"fill {len(field_values)} form field(s)")
    if sig_path_str:
        parts.append(f"stamp signature on page {int(params.get('signature_page') or 1)}")
    action_desc = " & ".join(parts) if parts else "save copy"

    valid = len(errors) == 0 and (bool(sig_path_str) or bool(field_values))
    if not sig_path_str and not field_values and not errors:
        errors.append("Provide form field values or select a PNG signature image.")

    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=errors,
        summary=f"Will {action_desc} -> {output.name}" if valid else None,
    )


def run_pdf_form_fill_sign(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_form_fill_sign(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Fill & Sign settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    sig_path_str = clean_path(params.get("signature_path"))
    field_values = _parse_field_values(params.get("field_values"))
    flatten_after = bool(params.get("flatten_after_fill", False))
    overwrite = bool(params.get("overwrite", False))

    filled_count = 0
    stamped = False

    with fitz.open(str(pdf_path)) as doc:
        ctx.log(f"Opening {pdf_path.name} for form fill & signature...")
        ctx.progress(15, 100, "Updating form fields...", percent=15.0)

        if field_values:
            for page in doc:
                for widget in page.widgets() or []:
                    fname = widget.field_name
                    if fname in field_values:
                        val = field_values[fname]
                        if widget.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                            widget.field_value = bool(val)
                        else:
                            widget.field_value = str(val)
                        widget.update()
                        filled_count += 1
            ctx.log(f"Populated {filled_count} PDF form field(s).")

        if sig_path_str:
            sig_path = Path(sig_path_str)
            sig_page = int(params.get("signature_page") or 1)
            x_pct = max(0.0, min(95.0, float(params.get("sig_x_percent") if params.get("sig_x_percent") not in (None, "") else 62)))
            y_pct = max(0.0, min(95.0, float(params.get("sig_y_percent") if params.get("sig_y_percent") not in (None, "") else 78)))
            w_pct = max(5.0, min(80.0, float(params.get("sig_width_percent") or 26)))

            page = doc[sig_page - 1]
            rect = page.rect
            img_w = (w_pct / 100.0) * rect.width
            # Preserve signature aspect ratio
            from PIL import Image

            with Image.open(sig_path) as sig_im:
                aspect = sig_im.height / max(sig_im.width, 1)
            img_h = img_w * aspect
            x0 = (x_pct / 100.0) * rect.width
            y0 = (y_pct / 100.0) * rect.height
            target_rect = fitz.Rect(x0, y0, x0 + img_w, y0 + img_h)

            ctx.log(f"Stamping signature {sig_path.name} onto page {sig_page}...")
            ctx.progress(65, 100, "Stamping PNG signature...", percent=65.0)
            page.insert_image(target_rect, filename=str(sig_path), overlay=True)
            stamped = True

        if flatten_after:
            ctx.log("Baking form fields permanently via doc.bake()...")
            doc.bake(annots=True, widgets=True)

        atomic_write_file(output, lambda tmp: doc.save(str(tmp), deflate=True), overwrite=overwrite)

    summary = (
        f"Saved signed/filled PDF ({filled_count} field(s) filled"
        + (", signature stamped" if stamped else "")
        + f") -> {output.name}"
    )
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "fields_filled": filled_count,
            "signature_stamped": stamped,
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_form_fill_sign",
        title="Fill & Sign PDF",
        section="pdf_lifehacks",
        description="Read and populate interactive PDF AcroForm fields and stamp a transparent PNG signature onto any page with visual placement.",
        icon="PenTool",
        ui_mode="pdf_form_sign",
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
                name="signature_path",
                label="Transparent PNG Signature (Optional)",
                type="file",
                required=False,
                accept=["png", "webp"],
                description="Choose a transparent PNG signature image to stamp onto the page.",
            ),
            ToolInputField(
                name="signature_page",
                label="Signature Page #",
                type="integer",
                required=False,
                default=1,
                min_value=1,
            ),
            ToolInputField(
                name="sig_x_percent",
                label="Signature X Position (%)",
                type="number",
                required=False,
                default=62,
                min_value=0,
                max_value=95,
            ),
            ToolInputField(
                name="sig_y_percent",
                label="Signature Y Position (%)",
                type="number",
                required=False,
                default=78,
                min_value=0,
                max_value=95,
            ),
            ToolInputField(
                name="sig_width_percent",
                label="Signature Width (%)",
                type="number",
                required=False,
                default=26,
                min_value=5,
                max_value=80,
            ),
            ToolInputField(
                name="flatten_after_fill",
                label="Flatten Form Fields After Filling",
                type="boolean",
                required=False,
                default=False,
                description="Bake populated fields into permanent page content.",
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_signed.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_form_fill_sign,
        runner=run_pdf_form_fill_sign,
    )
)
