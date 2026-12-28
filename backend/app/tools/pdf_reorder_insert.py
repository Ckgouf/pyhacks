from __future__ import annotations

from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, parse_page_selection


def _parse_order(raw: Any, total_pages: int) -> list[int]:
    if not raw:
        return list(range(1, total_pages + 1))
    if isinstance(raw, list):
        order = [int(x) for x in raw]
    else:
        tokens = [t.strip() for t in str(raw).split(",") if t.strip()]
        if not tokens:
            return list(range(1, total_pages + 1))
        order = []
        for tok in tokens:
            if "-" in tok:
                a, b = tok.split("-", 1)
                start, end = int(a.strip()), int(b.strip())
                step = 1 if end >= start else -1
                order.extend(range(start, end + step, step))
            else:
                order.append(int(tok))

    for p in order:
        if p < 1 or p > total_pages:
            raise ValueError(f"Page {p} in page_order is out of range (1-{total_pages}).")
    if not order:
        raise ValueError("Page order cannot be empty.")
    return order


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return pdf_path.with_name(f"{pdf_path.stem}_reordered.pdf")


def preview_pdf_reorder_insert(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    raw_insert = clean_path(params.get("insert_pdf_path"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a base PDF file."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid base .pdf file."])

    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return PreviewResult(valid=False, errors=["Base PDF is encrypted. Unlock it first."])
        total_pages = len(reader.pages)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read base PDF: {exc}"])

    errors: list[str] = []
    warnings: list[str] = []

    try:
        order = _parse_order(params.get("page_order"), total_pages)
    except ValueError as exc:
        errors.append(str(exc))
        order = list(range(1, total_pages + 1))

    insert_pages_count = 0
    if raw_insert:
        ins_path = Path(raw_insert)
        if not ins_path.is_file() or ins_path.suffix.lower() != ".pdf":
            errors.append("Inserted file must be a valid .pdf file.")
        else:
            try:
                ins_reader = PdfReader(str(ins_path))
                if ins_reader.is_encrypted:
                    errors.append("Inserted PDF is encrypted. Unlock it first.")
                else:
                    ins_selected = parse_page_selection(
                        str(params.get("insert_page_range") or ""), len(ins_reader.pages)
                    )
                    insert_pages_count = len(ins_selected)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Could not read inserted PDF: {exc}")

    insert_at = int(params.get("insert_at_position") or (len(order) + 1))
    if raw_insert and not (1 <= insert_at <= len(order) + 1):
        errors.append(f"Insert position must be between 1 and {len(order) + 1}.")

    output = _resolve_output(pdf_path, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        errors.append("Output path cannot overwrite the original PDF.")

    exists = output.exists()
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    final_count = len(order) + insert_pages_count
    ins_note = f" + inserting {insert_pages_count} page(s) at position {insert_at}" if insert_pages_count else ""
    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)] + ([raw_insert] if raw_insert else []),
        warnings=warnings,
        errors=errors,
        summary=f"Will produce {final_count}-page PDF (order: {len(order)} base pages{ins_note}) -> {output.name}"
        if valid
        else None,
    )


def run_pdf_reorder_insert(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_reorder_insert(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid reorder/insert settings.")

    pdf_path = Path(clean_path(params.get("pdf_path")))
    raw_insert = clean_path(params.get("insert_pdf_path"))
    output = Path(preview.output_paths[0])
    overwrite = bool(params.get("overwrite", False))

    base_reader = PdfReader(str(pdf_path))
    order = _parse_order(params.get("page_order"), len(base_reader.pages))

    insert_pages: list[Any] = []
    if raw_insert:
        ins_reader = PdfReader(raw_insert)
        ins_sel = parse_page_selection(
            str(params.get("insert_page_range") or ""), len(ins_reader.pages)
        )
        insert_pages = [ins_reader.pages[p - 1] for p in ins_sel]

    insert_at_idx = max(0, min(len(order), int(params.get("insert_at_position") or (len(order) + 1)) - 1))

    sequence: list[tuple[str, Any]] = [("base", base_reader.pages[p - 1]) for p in order]
    if insert_pages:
        for offset, page_obj in enumerate(insert_pages):
            sequence.insert(insert_at_idx + offset, ("insert", page_obj))

    ctx.log(
        f"Assembling {len(sequence)} pages ({len(order)} reordered + {len(insert_pages)} inserted)..."
    )
    writer = PdfWriter()
    try:
        for idx, (_src_tag, page_obj) in enumerate(sequence, start=1):
            writer.add_page(page_obj)
            ctx.progress(
                idx,
                len(sequence),
                f"Added page {idx}/{len(sequence)}",
                percent=10.0 + (idx / max(len(sequence), 1)) * 80.0,
            )

        def _write(tmp: Path) -> None:
            with tmp.open("wb") as fh:
                writer.write(fh)

        atomic_write_file(output, _write, overwrite=overwrite)
    finally:
        writer.close()

    summary = f"Saved {len(sequence)}-page reordered PDF -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "total_pages": len(sequence),
            "inserted_pages": len(insert_pages),
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_reorder_insert",
        title="Reorder & Insert PDF Pages",
        section="pdf_lifehacks",
        description="Drag-and-drop reorder pages visually and optionally insert pages from a second PDF at any 1-based page position.",
        icon="ArrowUpDown",
        ui_mode="page_reorder",
        inputs=[
            ToolInputField(
                name="pdf_path",
                label="Base PDF File",
                type="file",
                required=True,
                accept=["pdf"],
                inspector="pdf_info",
            ),
            ToolInputField(
                name="page_order",
                label="Page Order (Optional)",
                type="text",
                required=False,
                placeholder="Drag thumbnails below, or type e.g. 3, 1, 2 or 5-1 (reverse)",
            ),
            ToolInputField(
                name="insert_pdf_path",
                label="Second PDF to Insert (Optional)",
                type="file",
                required=False,
                accept=["pdf"],
                description="Optionally insert pages from another PDF into the base document.",
            ),
            ToolInputField(
                name="insert_page_range",
                label="Pages to Take from Second PDF",
                type="text",
                required=False,
                placeholder="Blank = all pages, or e.g. 1-2",
            ),
            ToolInputField(
                name="insert_at_position",
                label="Insert Before Page # (1 = Start)",
                type="integer",
                required=False,
                default=1,
                min_value=1,
                description="1 inserts at the beginning; N+1 appends at the end.",
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_reordered.pdf beside the original",
            ),
        ],
        preview_output=preview_pdf_reorder_insert,
        runner=run_pdf_reorder_insert,
    )
)
