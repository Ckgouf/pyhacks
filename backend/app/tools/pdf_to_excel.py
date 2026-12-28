from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
import pdfplumber
from pypdf import PdfReader

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, parse_page_selection


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".xlsx" else out.with_suffix(".xlsx")
    return pdf_path.with_name(f"{pdf_path.stem}_tables.xlsx")


def preview_pdf_to_excel(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file containing tables."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return PreviewResult(valid=False, errors=["This PDF is encrypted. Unlock it first."])
        total_pages = len(reader.pages)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    try:
        selected = parse_page_selection(str(params.get("page_range") or ""), total_pages)
    except ValueError as exc:
        return PreviewResult(valid=False, errors=[str(exc)], resolved_inputs=[str(pdf_path)])

    output = _resolve_output(pdf_path, params.get("output_path"))
    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will extract tables from {len(selected)} of {total_pages} pages -> {output.name}",
    )


def run_pdf_to_excel(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_to_excel(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid PDF -> Excel settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    sheet_mode = str(params.get("sheet_mode") or "per_table")
    overwrite = bool(params.get("overwrite", False))

    tables_found: list[tuple[int, int, list[list[str]]]] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        total_pages = len(pdf.pages)
        selected = parse_page_selection(str(params.get("page_range") or ""), total_pages)
        ctx.log(f"Scanning {len(selected)} page(s) in {pdf_path.name} with pdfplumber...")
        ctx.progress(5, 100, "Extracting PDF tables...", percent=5.0)

        for idx, page_num in enumerate(selected, start=1):
            page = pdf.pages[page_num - 1]
            extracted = page.extract_tables() or []
            if not extracted:
                # Fallback to text-based table strategy when ruling lines are faint/missing
                extracted = page.extract_tables({"vertical_strategy": "text", "horizontal_strategy": "text"}) or []
                extracted = [t for t in extracted if len(t) >= 2 and len(t[0]) >= 2]

            for t_idx, raw_table in enumerate(extracted, start=1):
                cleaned_rows = [
                    [(cell or "").strip() if cell is not None else "" for cell in row]
                    for row in raw_table
                    if row and any(c is not None and str(c).strip() for c in row)
                ]
                if cleaned_rows:
                    tables_found.append((page_num, t_idx, cleaned_rows))

            ctx.log(f"[{idx}/{len(selected)}] Page {page_num}: found {len(extracted)} table(s)")
            ctx.progress(
                idx,
                len(selected),
                f"Scanned page {page_num}/{total_pages}",
                percent=8.0 + (idx / max(len(selected), 1)) * 75.0,
            )

    if not tables_found:
        raise ValueError(
            "No tables were detected in the selected pages. Try verifying the PDF contains selectable text tables."
        )

    ctx.log(f"Writing {len(tables_found)} extracted table(s) into {output.name}...")
    ctx.progress(88, 100, "Saving Excel workbook...", percent=88.0)

    wb = openpyxl.Workbook()
    default_ws = wb.active

    if sheet_mode == "combined":
        ws = default_ws
        ws.title = "Extracted Tables"
        for page_num, t_idx, rows in tables_found:
            ws.append([f"--- Page {page_num} · Table {t_idx} ---"])
            for r in rows:
                ws.append(r)
            ws.append([])
    else:
        wb.remove(default_ws)
        for i, (page_num, t_idx, rows) in enumerate(tables_found, start=1):
            title = f"P{page_num}_T{t_idx}"[:31]
            if title in wb.sheetnames:
                title = f"Table_{i}"[:31]
            ws = wb.create_sheet(title=title)
            for r in rows:
                ws.append(r)

    atomic_write_file(output, lambda tmp: wb.save(str(tmp)), overwrite=overwrite)

    summary = f"Extracted {len(tables_found)} table(s) into {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "tables_extracted": len(tables_found),
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_to_excel",
        title="PDF -> Excel",
        section="converters",
        description="Extract tables from PDF pages directly into an Excel (.xlsx) workbook via pdfplumber + openpyxl.",
        icon="FileSpreadsheet",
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
                name="page_range",
                label="Page Range (Optional)",
                type="text",
                required=False,
                placeholder="Blank = all pages, or e.g. 1-3, 5",
            ),
            ToolInputField(
                name="sheet_mode",
                label="Workbook Layout",
                type="select",
                required=True,
                default="per_table",
                options=[
                    SelectOption(label="One Worksheet per Table", value="per_table"),
                    SelectOption(label="All Tables on One Sheet", value="combined"),
                ],
            ),
            ToolInputField(
                name="output_path",
                label="Output Excel Path (Optional)",
                type="save_file",
                required=False,
                accept=["xlsx"],
                save_default_ext="xlsx",
                placeholder="Defaults to <name>_tables.xlsx beside the PDF",
            ),
        ],
        preview_output=preview_pdf_to_excel,
        runner=run_pdf_to_excel,
    )
)
