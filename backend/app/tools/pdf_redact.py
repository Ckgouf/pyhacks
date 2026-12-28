from __future__ import annotations

import json
import re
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
    return pdf_path.with_name(f"{pdf_path.stem}_redacted.pdf")


def _parse_boxes(raw: Any) -> list[dict[str, Any]]:
    if not raw:
        return []
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return []
    if not isinstance(raw, list):
        return []
    return [b for b in raw if isinstance(b, dict)]


def _parse_terms(raw: object) -> list[str]:
    text = str(raw or "").strip()
    if not text:
        return []
    return [line.strip() for line in re.split(r"[\r\n,;]+", text) if line.strip()]


def preview_pdf_redact(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    terms = _parse_terms(params.get("redact_terms"))
    boxes = _parse_boxes(params.get("redact_boxes"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to redact."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PreviewResult(valid=False, errors=["PDF is encrypted. Unlock it first."])
            total_pages = len(doc)
            term_hits = 0
            if terms:
                for page in doc:
                    for term in terms:
                        term_hits += len(page.search_for(term))
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    errors: list[str] = []
    warnings: list[str] = []
    if not terms and not boxes:
        errors.append("Enter keywords/phrases to redact or draw redaction boxes on the page preview.")
    if terms and term_hits == 0 and not boxes:
        warnings.append("None of the specified keywords were found in selectable PDF text.")

    output = _resolve_output(pdf_path, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        errors.append("Output path cannot overwrite the original PDF.")

    exists = output.exists()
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
        summary=(
            f"True redaction across {total_pages} pages: {term_hits} keyword match(es) + {len(boxes)} drawn box(es) -> {output.name}"
            if valid
            else None
        ),
    )


def run_pdf_redact(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_redact(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid redaction settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    terms = _parse_terms(params.get("redact_terms"))
    boxes = _parse_boxes(params.get("redact_boxes"))
    overwrite = bool(params.get("overwrite", False))

    total_redactions = 0

    with fitz.open(str(pdf_path)) as doc:
        total_pages = len(doc)
        ctx.log(
            f"Applying TRUE redaction (stripping underlying text & image pixels) on {pdf_path.name}..."
        )
        ctx.progress(5, 100, "Locating redaction regions...", percent=5.0)

        for idx, page in enumerate(doc, start=1):
            rect = page.rect
            page_hits = 0

            for term in terms:
                for quad_or_rect in page.search_for(term):
                    page.add_redact_annot(quad_or_rect, fill=(0, 0, 0))
                    page_hits += 1

            for b in boxes:
                if int(b.get("page") or 1) != idx:
                    continue
                x0 = (max(0.0, min(100.0, float(b.get("x_pct", 0)))) / 100.0) * rect.width
                y0 = (max(0.0, min(100.0, float(b.get("y_pct", 0)))) / 100.0) * rect.height
                x1 = x0 + (max(0.5, min(100.0, float(b.get("w_pct", 10)))) / 100.0) * rect.width
                y1 = y0 + (max(0.5, min(100.0, float(b.get("h_pct", 5)))) / 100.0) * rect.height
                page.add_redact_annot(fitz.Rect(x0, y0, min(rect.width, x1), min(rect.height, y1)), fill=(0, 0, 0))
                page_hits += 1

            if page_hits > 0:
                # Permanently remove underlying text AND overlapping image pixels
                page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
                total_redactions += page_hits
                ctx.log(f"Page {idx}: permanently redacted {page_hits} region(s)")

            ctx.progress(
                idx,
                total_pages,
                f"Processed page {idx}/{total_pages}",
                percent=10.0 + (idx / max(total_pages, 1)) * 78.0,
            )

        ctx.log("Scrubbing orphaned PDF objects with doc.ez_save()...")
        atomic_write_file(output, lambda tmp: doc.ez_save(str(tmp)), overwrite=overwrite)

    summary = f"Permanently redacted {total_redactions} region(s) with garbage collection -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "redactions_applied": total_redactions,
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_redact",
        title="True PDF Redaction",
        section="pdf_lifehacks",
        description="Permanently destroy sensitive text and overlapping image pixels via PyMuPDF apply_redactions() + ez_save() garbage collection.",
        icon="EyeOff",
        ui_mode="pdf_redactor",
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
                name="redact_terms",
                label="Keywords / Phrases to Redact (Optional)",
                type="textarea",
                required=False,
                placeholder="One word or phrase per line (or comma-separated). You can also draw redaction boxes on the page preview below.",
            ),
            ToolInputField(
                name="output_path",
                label="Output Redacted PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_redacted.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_redact,
        runner=run_pdf_redact,
    )
)
