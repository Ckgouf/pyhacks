from __future__ import annotations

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
    return pdf_path.with_name(f"{pdf_path.stem}_clean_meta.pdf")


def preview_pdf_metadata_cleaner(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to scrub metadata."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PreviewResult(valid=False, errors=["PDF is encrypted. Unlock it first."])
            meta = {k: v for k, v in (doc.metadata or {}).items() if v}
            has_xml = bool(doc.get_xml_metadata())
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    output = _resolve_output(pdf_path, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        return PreviewResult(valid=False, errors=["Output path cannot overwrite the original PDF."])

    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    xml_note = " + XMP XML metadata" if has_xml else ""
    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Found {len(meta)} metadata field(s){xml_note} to scrub -> {output.name}",
        extra={"detected_metadata": meta, "has_xml_metadata": has_xml},
    )


def run_pdf_metadata_cleaner(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_metadata_cleaner(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid PDF metadata cleaner inputs.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    overwrite = bool(params.get("overwrite", False))

    stripped_keys: list[str] = []
    with fitz.open(str(pdf_path)) as doc:
        before_meta = {k: v for k, v in (doc.metadata or {}).items() if v}
        has_xml = bool(doc.get_xml_metadata())
        ctx.log(f"Inspecting metadata in {pdf_path.name}...")
        for k, v in before_meta.items():
            stripped_keys.append(k)
            ctx.log(f"  Removing {k}: {str(v)[:80]}")
        if has_xml:
            ctx.log("  Removing embedded XMP XML metadata stream")

        ctx.progress(40, 100, "Scrubbing metadata and XMP stream...", percent=40.0)
        doc.set_metadata({})
        try:
            doc.del_xml_metadata()
        except Exception:  # noqa: BLE001
            pass

        atomic_write_file(output, lambda tmp: doc.ez_save(str(tmp)), overwrite=overwrite)

    summary = f"Scrubbed {len(stripped_keys)} metadata field(s)" + (
        " + XMP XML" if has_xml else ""
    ) + f" -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "fields_removed": len(stripped_keys),
            "xml_removed": has_xml,
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_metadata_cleaner",
        title="PDF Metadata Cleaner",
        section="pdf_lifehacks",
        description="Strip author, title, creator, producer, timestamps, and XMP XML metadata from a PDF before sharing.",
        icon="Eraser",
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
                name="output_path",
                label="Output Clean PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_clean_meta.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_metadata_cleaner,
        runner=run_pdf_metadata_cleaner,
    )
)
