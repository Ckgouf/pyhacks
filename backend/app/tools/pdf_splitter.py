from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import fitz
from pypdf import PdfReader, PdfWriter

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")
    return (cleaned or "section")[:70]


def _resolve_output_dir(pdf_path: Path, raw_dir: object) -> Path:
    cleaned = clean_path(raw_dir)
    if cleaned:
        return Path(cleaned)
    return pdf_path.parent / f"{pdf_path.stem}_split"


def _compute_bookmark_ranges(pdf_path: Path, total_pages: int) -> list[tuple[str, int, int]]:
    """Return list of (title, start_1based, end_1based) for top-level bookmarks."""
    top_entries: list[tuple[str, int]] = []
    with fitz.open(str(pdf_path)) as doc:
        toc = doc.get_toc(simple=True)
        for level, title, page in toc:
            if level == 1 and 1 <= page <= total_pages:
                top_entries.append((str(title or "Section"), int(page)))

    if not top_entries:
        return []

    # Sort by page while preserving order for same-page bookmarks, deduplicating identical start pages
    deduped: list[tuple[str, int]] = []
    seen_pages: set[int] = set()
    for title, page in sorted(top_entries, key=lambda x: x[1]):
        if page not in seen_pages:
            seen_pages.add(page)
            deduped.append((title, page))

    ranges: list[tuple[str, int, int]] = []
    for idx, (title, start_page) in enumerate(deduped):
        end_page = (
            deduped[idx + 1][1] - 1 if idx + 1 < len(deduped) else total_pages
        )
        if end_page >= start_page:
            ranges.append((title, start_page, end_page))
    return ranges


def _compute_chunks(
    pdf_path: Path, split_mode: str, pages_per_chunk: int, total_pages: int
) -> tuple[list[tuple[str, int, int]], list[str]]:
    if split_mode == "bookmarks":
        ranges = _compute_bookmark_ranges(pdf_path, total_pages)
        if not ranges:
            return [], ["This PDF has no top-level bookmarks/outline entries to split by."]
        chunks = [
            (f"{idx:02d}_{_sanitize_filename(title)}.pdf", start, end)
            for idx, (title, start, end) in enumerate(ranges, start=1)
        ]
        return chunks, []

    if pages_per_chunk < 1:
        return [], ["Pages per chunk must be at least 1."]

    num_chunks = math.ceil(total_pages / pages_per_chunk)
    chunks = []
    for idx in range(num_chunks):
        start = idx * pages_per_chunk + 1
        end = min(total_pages, start + pages_per_chunk - 1)
        chunks.append((f"{pdf_path.stem}_part_{idx + 1:03d}_p{start}-{end}.pdf", start, end))
    return chunks, []


def preview_pdf_splitter(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    split_mode = str(params.get("split_mode") or "every_n")
    pages_per_chunk = int(params.get("pages_per_chunk") or 5)
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to split."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return PreviewResult(
                valid=False,
                errors=["This PDF is encrypted. Unlock it first before splitting."],
            )
        total_pages = len(reader.pages)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    chunks, errors = _compute_chunks(pdf_path, split_mode, pages_per_chunk, total_pages)
    if errors:
        return PreviewResult(valid=False, errors=errors, resolved_inputs=[str(pdf_path)])

    out_dir = _resolve_output_dir(pdf_path, params.get("output_dir"))
    planned_paths = [out_dir / fname for fname, _, _ in chunks]
    existing = [str(p) for p in planned_paths if p.exists()]
    warnings: list[str] = []
    if existing and not overwrite:
        warnings.append(f"{len(existing)} split PDF file(s) already exist in {out_dir.name}/.")

    mode_desc = (
        f"every {pages_per_chunk} page(s)"
        if split_mode == "every_n"
        else "top-level bookmarks"
    )
    return PreviewResult(
        valid=True,
        output_paths=[str(out_dir)],
        output_exists=len(existing) > 0,
        existing_paths=existing[:10],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will split {total_pages} pages by {mode_desc} into {len(chunks)} PDF files inside {out_dir.name}/",
    )


def run_pdf_splitter(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_splitter(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid PDF split settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    out_dir = Path(preview.output_paths[0])
    split_mode = str(params.get("split_mode") or "every_n")
    pages_per_chunk = int(params.get("pages_per_chunk") or 5)
    overwrite = bool(params.get("overwrite", False))

    reader = PdfReader(str(pdf_path))
    total_pages = len(reader.pages)
    chunks, errors = _compute_chunks(pdf_path, split_mode, pages_per_chunk, total_pages)
    if errors:
        raise ValueError("; ".join(errors))

    out_dir.mkdir(parents=True, exist_ok=True)
    total_chunks = len(chunks)
    ctx.log(f"Splitting {pdf_path.name} ({total_pages} pages) into {total_chunks} file(s)...")
    ctx.progress(0, total_chunks, "Starting split...", percent=5.0)

    created: list[str] = []
    for idx, (fname, start, end) in enumerate(chunks, start=1):
        target = out_dir / fname
        writer = PdfWriter()
        try:
            for p_idx in range(start - 1, end):
                writer.add_page(reader.pages[p_idx])

            def _write(tmp: Path, w: PdfWriter = writer) -> None:
                with tmp.open("wb") as fh:
                    w.write(fh)

            atomic_write_file(target, _write, overwrite=overwrite)
        finally:
            writer.close()

        created.append(str(target))
        ctx.log(f"[{idx}/{total_chunks}] Created {fname} (pages {start}-{end})")
        ctx.progress(
            idx,
            total_chunks,
            f"Wrote {fname}",
            percent=8.0 + (idx / total_chunks) * 90.0,
        )

    summary = f"Split {pdf_path.name} into {len(created)} PDF files in {out_dir.name}/"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(out_dir)],
        summary=summary,
        metrics={"files_created": len(created), "source_pages": total_pages},
    )


registry.register(
    ToolSpec(
        id="pdf_splitter",
        title="Split Every N Pages / Bookmarks",
        section="pdf_lifehacks",
        description="Slice a PDF into fixed N-page chunks or split automatically by top-level bookmark chapters into an output folder.",
        icon="Split",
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
                name="split_mode",
                label="Split Mode",
                type="select",
                required=True,
                default="every_n",
                options=[
                    SelectOption(label="Split Every N Pages", value="every_n"),
                    SelectOption(label="Split by Top-Level Bookmarks", value="bookmarks"),
                ],
            ),
            ToolInputField(
                name="pages_per_chunk",
                label="Pages Per File",
                type="integer",
                required=True,
                default=5,
                min_value=1,
                visible_when={"split_mode": "every_n"},
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to <name>_split/ beside the original PDF",
            ),
        ],
        preview_output=preview_pdf_splitter,
        runner=run_pdf_splitter,
    )
)
