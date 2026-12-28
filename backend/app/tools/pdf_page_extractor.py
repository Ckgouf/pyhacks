from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry


def _parse_int(value: Any, label: str) -> int | None:
    if value is None or value == "":
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a whole number.") from None
    return parsed


def _resolve_output_path(
    pdf_path: Path, start_page: int, end_page: int, raw_output: str | None
) -> Path:
    cleaned = (raw_output or "").strip().strip("\"'")
    if cleaned:
        out = Path(cleaned)
        if out.suffix.lower() != ".pdf":
            out = out.with_suffix(".pdf")
        return out
    return pdf_path.with_name(f"{pdf_path.stem}_pages_{start_page}-{end_page}.pdf")


def preview_extract_pages(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = str(params.get("pdf_path") or "").strip().strip("\"'")
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(
            valid=False,
            errors=["Select a PDF file to extract pages from."],
        )

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(
            valid=False,
            errors=["Please select a valid .pdf file."],
        )

    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return PreviewResult(
                valid=False,
                errors=["This PDF is encrypted. Decrypt it with permission first."],
            )
        total_pages = len(reader.pages)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(
            valid=False,
            errors=[f"Could not read PDF: {exc}"],
        )

    if total_pages == 0:
        return PreviewResult(
            valid=False,
            errors=["This PDF has 0 pages."],
        )

    errors: list[str] = []
    warnings: list[str] = []

    try:
        start_page = _parse_int(params.get("start_page"), "Start page")
    except ValueError as exc:
        errors.append(str(exc))
        start_page = None

    try:
        end_page = _parse_int(params.get("end_page"), "End page")
    except ValueError as exc:
        errors.append(str(exc))
        end_page = None

    if start_page is None:
        errors.append("Enter a start page.")
    if end_page is None:
        errors.append("Enter an end page.")

    if start_page is not None and end_page is not None:
        if not (1 <= start_page <= end_page <= total_pages):
            errors.append(
                f"Invalid page range ({start_page}-{end_page}). Must satisfy 1 <= start <= end <= {total_pages}."
            )

    if errors:
        return PreviewResult(valid=False, errors=errors, resolved_inputs=[str(pdf_path)])

    assert start_page is not None and end_page is not None
    output = _resolve_output_path(
        pdf_path, start_page, end_page, params.get("output_path")
    )

    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        return PreviewResult(
            valid=False,
            output_paths=[str(output)],
            resolved_inputs=[str(pdf_path)],
            errors=["Output path cannot overwrite the original PDF."],
        )

    output_exists = output.exists()
    existing_paths = [str(output)] if output_exists else []
    if output_exists and not overwrite:
        warnings.append(
            f"Output already exists: {output.name}. Confirm overwrite or pick a different path."
        )

    extracted_count = end_page - start_page + 1
    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=output_exists,
        existing_paths=existing_paths,
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will extract {extracted_count} page{'s' if extracted_count != 1 else ''} ({start_page}-{end_page} of {total_pages}) into {output.name}",
    )


def run_extract_pages(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_extract_pages(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid extraction parameters.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    start_page = int(params["start_page"])
    end_page = int(params["end_page"])
    overwrite = bool(params.get("overwrite", False))

    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        raise ValueError("Output path cannot overwrite the original PDF.")

    if output.exists() and not overwrite:
        raise FileExistsError(
            f"Output already exists, so nothing was changed: {output}"
        )

    output.parent.mkdir(parents=True, exist_ok=True)

    ctx.log(f"Opening {pdf_path.name} ...")
    reader = PdfReader(str(pdf_path))
    if reader.is_encrypted:
        raise ValueError("This PDF is encrypted. Decrypt it with permission first.")

    total_pages = len(reader.pages)
    if not (1 <= start_page <= end_page <= total_pages):
        raise ValueError(
            f"Invalid page range ({start_page}-{end_page}) for {total_pages}-page PDF."
        )

    page_count = end_page - start_page + 1
    ctx.log(
        f"Extracting pages {start_page}-{end_page} ({page_count} of {total_pages} pages)..."
    )
    ctx.progress(0, page_count, "Extracting pages...", percent=5.0)

    writer = PdfWriter()
    try:
        for idx, page_number in enumerate(range(start_page - 1, end_page), start=1):
            writer.add_page(reader.pages[page_number])
            pct = 5.0 + (idx / page_count) * 80.0
            ctx.progress(
                idx,
                page_count,
                f"Extracted page {page_number + 1} ({idx}/{page_count})",
                percent=pct,
            )

        ctx.log(f"Writing output PDF to {output} ...")
        ctx.progress(page_count, page_count, "Saving extracted PDF...", percent=92.0)

        if not overwrite:
            # Exclusive creation ('xb') prevents accidental overwriting.
            with output.open("xb") as output_file:
                writer.write(output_file)
        else:
            fd, tmp_name = tempfile.mkstemp(
                prefix=".pyhacks_extract_", suffix=".pdf", dir=str(output.parent)
            )
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as output_file:
                    writer.write(output_file)
                os.replace(tmp_path, output)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
    finally:
        writer.close()

    summary = f"Extracted pages {start_page}-{end_page} ({page_count} pages) into {output.name}"
    ctx.log(summary, level="success")
    ctx.log("The original PDF was not modified.")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "source_total_pages": total_pages,
            "start_page": start_page,
            "end_page": end_page,
            "extracted_pages": page_count,
            "output_size_bytes": output.stat().st_size if output.exists() else 0,
        },
    )


PDF_PAGE_EXTRACTOR_SPEC = ToolSpec(
    id="pdf_page_extractor",
    title="Extract Page Range",
    section="pdf_lifehacks",
    description="Extract a range of pages from a PDF into a separate file without modifying the original.",
    icon="Scissors",
    inputs=[
        ToolInputField(
            name="pdf_path",
            label="Source PDF File",
            type="file",
            required=True,
            description="Pick or drop a PDF. Page count is automatically detected on selection.",
            accept=["pdf"],
            inspector="pdf_info",
        ),
        ToolInputField(
            name="start_page",
            label="Start Page",
            type="integer",
            required=True,
            default=1,
            min_value=1,
            description="First page to include (1-based).",
        ),
        ToolInputField(
            name="end_page",
            label="End Page",
            type="integer",
            required=True,
            default=1,
            min_value=1,
            description="Last page to include (auto-filled with total page count).",
        ),
        ToolInputField(
            name="output_path",
            label="Output PDF Path (Optional)",
            type="save_file",
            required=False,
            placeholder="Defaults to <name>_pages_<start>-<end>.pdf beside the original",
            accept=["pdf"],
            save_default_ext="pdf",
        ),
    ],
    preview_output=preview_extract_pages,
    runner=run_extract_pages,
    non_destructive_note="Original PDF is never modified. Uses exclusive creation ('xb') unless overwrite is confirmed.",
)

registry.register(PDF_PAGE_EXTRACTOR_SPEC)
