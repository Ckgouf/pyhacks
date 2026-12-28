from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, parse_page_selection


def _parse_rotations(raw: Any, total_pages: int) -> dict[int, int]:
    if not raw:
        return {}
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return {}
        try:
            raw = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid rotations JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError("Rotations must be a mapping of page number to angle (90/180/270).")

    parsed: dict[int, int] = {}
    for k, v in raw.items():
        page_num = int(k)
        angle = int(v) % 360
        if page_num < 1 or page_num > total_pages:
            raise ValueError(f"Rotation page {page_num} is out of range (1-{total_pages}).")
        if angle not in (0, 90, 180, 270):
            raise ValueError(f"Rotation angle for page {page_num} must be 0, 90, 180, or 270.")
        if angle != 0:
            parsed[page_num] = angle
    return parsed


def _parse_deletions(raw: Any, total_pages: int) -> set[int]:
    if not raw:
        return set()
    if isinstance(raw, list):
        result: set[int] = set()
        for item in raw:
            p = int(item)
            if p < 1 or p > total_pages:
                raise ValueError(f"Delete page {p} is out of range (1-{total_pages}).")
            result.add(p)
        return result
    if isinstance(raw, str) and raw.strip():
        return set(parse_page_selection(raw, total_pages))
    return set()


def _resolve_output(pdf_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return pdf_path.with_name(f"{pdf_path.stem}_edited.pdf")


def preview_page_rotator_deleter(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to edit pages."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return PreviewResult(
                valid=False,
                errors=["This PDF is encrypted. Unlock it first before editing pages."],
            )
        total_pages = len(reader.pages)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    errors: list[str] = []
    warnings: list[str] = []

    rotate_all = int(params.get("rotate_all") or 0) % 360
    if rotate_all not in (0, 90, 180, 270):
        errors.append("Rotate All angle must be 0, 90, 180, or 270.")

    try:
        per_page_rotations = _parse_rotations(params.get("page_rotations"), total_pages)
    except ValueError as exc:
        errors.append(str(exc))
        per_page_rotations = {}

    try:
        deleted_pages = _parse_deletions(params.get("delete_pages"), total_pages)
    except ValueError as exc:
        errors.append(str(exc))
        deleted_pages = set()

    remaining_count = total_pages - len(deleted_pages)
    if remaining_count <= 0:
        errors.append("You cannot delete every page — at least 1 page must remain.")

    has_changes = bool(rotate_all or per_page_rotations or deleted_pages)
    if not has_changes and not errors:
        warnings.append("No rotations or deletions selected yet; output will be an identical copy.")

    output = _resolve_output(pdf_path, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        errors.append("Output path cannot overwrite the original PDF.")

    exists = output.exists()
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    rotated_effective = sum(
        1
        for p in range(1, total_pages + 1)
        if p not in deleted_pages and ((rotate_all + per_page_rotations.get(p, 0)) % 360 != 0)
    )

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
            f"Will save {remaining_count} of {total_pages} pages "
            f"({len(deleted_pages)} deleted, {rotated_effective} rotated) -> {output.name}"
            if valid
            else None
        ),
    )


def run_page_rotator_deleter(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_page_rotator_deleter(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid page edit settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    overwrite = bool(params.get("overwrite", False))
    rotate_all = int(params.get("rotate_all") or 0) % 360

    reader = PdfReader(str(pdf_path))
    total_pages = len(reader.pages)
    per_page_rotations = _parse_rotations(params.get("page_rotations"), total_pages)
    deleted_pages = _parse_deletions(params.get("delete_pages"), total_pages)

    ctx.log(
        f"Editing {pdf_path.name} ({total_pages} pages): "
        f"deleting {len(deleted_pages)} page(s), applying rotations..."
    )
    ctx.progress(5, 100, "Processing pages...", percent=5.0)

    writer = PdfWriter()
    kept = 0
    rotated_count = 0

    try:
        for page_num in range(1, total_pages + 1):
            if page_num in deleted_pages:
                ctx.log(f"Skipping deleted page {page_num}")
                continue
            page = reader.pages[page_num - 1]
            angle = (rotate_all + per_page_rotations.get(page_num, 0)) % 360
            if angle:
                page.rotate(angle)
                rotated_count += 1
                ctx.log(f"Rotated page {page_num} by {angle} deg")
            writer.add_page(page)
            kept += 1
            ctx.progress(
                page_num,
                total_pages,
                f"Processed page {page_num}/{total_pages}",
                percent=10.0 + (page_num / total_pages) * 78.0,
            )

        if reader.metadata:
            writer.add_metadata(reader.metadata)

        def _write(tmp: Path) -> None:
            with tmp.open("wb") as fh:
                writer.write(fh)

        atomic_write_file(output, _write, overwrite=overwrite)
    finally:
        writer.close()

    summary = (
        f"Saved {kept} pages ({len(deleted_pages)} deleted, {rotated_count} rotated) -> {output.name}"
    )
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "kept_pages": kept,
            "deleted_pages": len(deleted_pages),
            "rotated_pages": rotated_count,
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_page_rotator_deleter",
        title="Page Rotator & Deleter",
        section="pdf_lifehacks",
        description="Inspect page thumbnails, rotate specific pages (90/180/270 deg) or delete unwanted pages, and save a clean new PDF.",
        icon="RotateCw",
        ui_mode="page_editor",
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
                name="rotate_all",
                label="Quick Rotate All Pages",
                type="select",
                required=False,
                default="0",
                options=[
                    SelectOption(label="No global rotation (0 deg)", value="0"),
                    SelectOption(label="90 deg clockwise", value="90"),
                    SelectOption(label="180 deg", value="180"),
                    SelectOption(label="270 deg (90 counter-clockwise)", value="270"),
                ],
            ),
            ToolInputField(
                name="delete_pages",
                label="Pages to Delete (Optional)",
                type="text",
                required=False,
                placeholder="e.g. 2, 5-7 (or click Delete on page thumbnails below)",
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_edited.pdf beside the original",
            ),
        ],
        preview_output=preview_page_rotator_deleter,
        runner=run_page_rotator_deleter,
    )
)
