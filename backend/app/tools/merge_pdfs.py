from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any

from pypdf import PdfWriter

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry


def natural_key(path: Path) -> list[int | str]:
    """Sort file2.pdf before file10.pdf."""
    return [
        int(part) if part.isdecimal() else part.lower()
        for part in re.split(r"(\d+)", path.name)
    ]


def _normalize_output_path(raw_output: str | None, first_input: Path) -> Path:
    cleaned = (raw_output or "").strip().strip("\"'")
    if cleaned:
        out = Path(cleaned)
        if out.suffix.lower() != ".pdf":
            out = out.with_suffix(".pdf")
        return out
    base_dir = first_input if first_input.is_dir() else first_input.parent
    return base_dir / "merged.pdf"


def _collect_inputs(
    raw_inputs: list[str],
    output: Path,
    natural_sort_folders: bool = True,
) -> tuple[list[Path], list[str], list[str]]:
    files: list[Path] = []
    warnings: list[str] = []
    errors: list[str] = []

    resolved_output = output.resolve(strict=False)

    for raw in raw_inputs:
        cleaned = str(raw).strip().strip("\"'")
        if not cleaned:
            continue
        item = Path(cleaned)
        if not item.exists():
            errors.append(f"Path not found: {item}")
            continue
        if item.is_dir():
            found = [
                f
                for f in item.iterdir()
                if f.is_file()
                and f.suffix.lower() == ".pdf"
                and f.resolve(strict=False) != resolved_output
            ]
            if not found:
                warnings.append(f"No PDF files found in folder: {item}")
                continue
            sort_key = natural_key if natural_sort_folders else (lambda p: p.name.lower())
            files.extend(sorted(found, key=sort_key))
        elif item.is_file():
            if item.suffix.lower() != ".pdf":
                errors.append(f"Not a PDF file: {item.name}")
                continue
            if item.resolve(strict=False) == resolved_output:
                errors.append(f"Output file cannot overwrite an input PDF: {item}")
                continue
            files.append(item)
        else:
            errors.append(f"Unsupported path: {item}")

    return files, warnings, errors


def preview_merge_pdfs(params: dict[str, Any]) -> PreviewResult:
    raw_inputs = params.get("inputs") or []
    if isinstance(raw_inputs, str):
        raw_inputs = [raw_inputs] if raw_inputs.strip() else []
    natural_sort = bool(params.get("natural_sort_folders", True))
    overwrite = bool(params.get("overwrite", False))

    if not raw_inputs:
        return PreviewResult(
            valid=False,
            errors=["Add at least one PDF file or a folder containing PDFs."],
        )

    first_valid: Path | None = None
    for raw in raw_inputs:
        p = Path(str(raw).strip().strip("\"'"))
        if p.exists():
            first_valid = p
            break

    if first_valid is None:
        return PreviewResult(
            valid=False,
            errors=["None of the selected input paths exist on disk."],
        )

    output = _normalize_output_path(params.get("output_path"), first_valid)
    files, warnings, errors = _collect_inputs(raw_inputs, output, natural_sort)

    if not files and not errors:
        errors.append("No PDF files were found in the selected inputs.")

    output_exists = output.exists()
    existing_paths = [str(output)] if output_exists else []
    if output_exists and not overwrite:
        warnings.append(
            f"Output file already exists: {output.name}. Confirm overwrite or choose a different output path."
        )

    valid = len(errors) == 0 and len(files) > 0
    summary = (
        f"Ready to merge {len(files)} PDF file{'s' if len(files) != 1 else ''} into {output.name}"
        if valid
        else None
    )

    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=output_exists,
        existing_paths=existing_paths,
        resolved_inputs=[str(f) for f in files],
        warnings=warnings,
        errors=errors,
        summary=summary,
    )


def run_merge_pdfs(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    raw_inputs = params.get("inputs") or []
    if isinstance(raw_inputs, str):
        raw_inputs = [raw_inputs] if raw_inputs.strip() else []
    natural_sort = bool(params.get("natural_sort_folders", True))
    overwrite = bool(params.get("overwrite", False))

    preview = preview_merge_pdfs(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid merge configuration.")

    output = Path(preview.output_paths[0])
    files = [Path(p) for p in preview.resolved_inputs]

    # Guard against overwriting any input file even if overwrite=True.
    resolved_output = output.resolve(strict=False)
    for f in files:
        if f.resolve(strict=False) == resolved_output:
            raise ValueError(f"Output path cannot match an input file: {f}")

    if output.exists() and not overwrite:
        raise FileExistsError(
            f"Output file already exists and overwrite is disabled: {output}"
        )

    output.parent.mkdir(parents=True, exist_ok=True)

    total = len(files)
    ctx.log(f"Merging {total} PDF file{'s' if total != 1 else ''} (preserving bookmarks)...")
    ctx.progress(0, total, f"Starting merge of {total} files...", percent=2.0)

    writer = PdfWriter()
    try:
        for idx, pdf_file in enumerate(files, start=1):
            ctx.log(f"[{idx}/{total}] Appending {pdf_file.name}")
            try:
                writer.append(str(pdf_file))
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(f"Failed while reading '{pdf_file.name}': {exc}") from exc
            pct = 5.0 + (idx / total) * 80.0
            ctx.progress(idx, total, f"Appended {pdf_file.name}", percent=pct)

        total_pages = len(writer.pages)
        ctx.log(f"Writing {total_pages} pages to {output} ...")
        ctx.progress(total, total, "Writing merged PDF...", percent=92.0)

        if not overwrite:
            with output.open("xb") as out_fh:
                writer.write(out_fh)
        else:
            fd, tmp_name = tempfile.mkstemp(
                prefix=".pyhacks_merge_", suffix=".pdf", dir=str(output.parent)
            )
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as out_fh:
                    writer.write(out_fh)
                os.replace(tmp_path, output)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
    finally:
        writer.close()

    summary = f"Saved {total} files ({total_pages} pages) to {output.name}"
    ctx.log(summary, level="success")
    ctx.log("Original input PDFs were not modified.")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "files_merged": total,
            "total_pages": total_pages,
            "output_size_bytes": output.stat().st_size if output.exists() else 0,
        },
    )


MERGE_PDFS_SPEC = ToolSpec(
    id="merge_pdfs",
    title="Merge PDFs",
    section="pdf_lifehacks",
    description="Combine multiple PDFs or an entire folder into one document with natural sorting and bookmark preservation.",
    icon="FileStack",
    inputs=[
        ToolInputField(
            name="inputs",
            label="Input PDFs or Folders",
            type="files_or_folders",
            required=True,
            description="Select PDF files or folders. Drag and drop to add, and reorder items in the sequence you want.",
            accept=["pdf"],
        ),
        ToolInputField(
            name="natural_sort_folders",
            label="Natural Sort for Folders",
            type="boolean",
            required=False,
            default=True,
            description="Sort folder files naturally (e.g., file2.pdf before file10.pdf).",
        ),
        ToolInputField(
            name="output_path",
            label="Output PDF Path (Optional)",
            type="save_file",
            required=False,
            placeholder="Defaults to merged.pdf in the first input folder",
            accept=["pdf"],
            save_default_ext="pdf",
        ),
    ],
    preview_output=preview_merge_pdfs,
    runner=run_merge_pdfs,
    non_destructive_note="Original PDFs are never modified. Exclusive file creation is enforced unless overwrite is confirmed.",
)

registry.register(MERGE_PDFS_SPEC)
