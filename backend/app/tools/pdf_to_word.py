from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from pdf2docx import Converter
from pypdf import PdfReader

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry


_STEP_RE = re.compile(r"\[(\d+)/(\d+)\]")
_PAGE_RE = re.compile(r"\((\d+)/(\d+)\)")


class _ThreadJobLogHandler(logging.Handler):
    """Captures pdf2docx log lines emitted on this worker thread and maps progress."""

    def __init__(self, ctx: JobContext, thread_id: int) -> None:
        super().__init__(level=logging.INFO)
        self._ctx = ctx
        self._thread_id = thread_id
        self._step_percent = 10.0

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self._thread_id:
            return
        msg = self.format(record).strip()
        if not msg:
            return
        level = "warning" if record.levelno >= logging.WARNING else "info"
        self._ctx.log(msg, level=level)

        step_match = _STEP_RE.search(msg)
        if step_match:
            cur, tot = int(step_match.group(1)), int(step_match.group(2))
            if tot > 0:
                self._step_percent = min(92.0, 10.0 + (cur / tot) * 78.0)
                self._ctx.progress(cur, tot, msg, percent=self._step_percent)
                return

        page_match = _PAGE_RE.search(msg)
        if page_match:
            cur, tot = int(page_match.group(1)), int(page_match.group(2))
            if tot > 0:
                pct = min(95.0, max(self._step_percent, 20.0 + (cur / tot) * 72.0))
                self._ctx.progress(cur, tot, msg, percent=pct)


def _resolve_output_path(pdf_path: Path, raw_output: str | None) -> Path:
    cleaned = (raw_output or "").strip().strip("\"'")
    if cleaned:
        out = Path(cleaned)
        if out.suffix.lower() != ".docx":
            out = out.with_suffix(".docx")
        return out
    return pdf_path.with_name(f"{pdf_path.stem}_converted.docx")


def preview_pdf_to_word(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = str(params.get("pdf_path") or "").strip().strip("\"'")
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(
            valid=False,
            errors=["Select a PDF file to convert."],
        )

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file():
        return PreviewResult(
            valid=False,
            errors=[f"PDF file not found: {pdf_path}"],
        )

    if pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(
            valid=False,
            errors=["Please choose a .pdf file."],
        )

    page_count: int | None = None
    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return PreviewResult(
                valid=False,
                resolved_inputs=[str(pdf_path)],
                errors=["This PDF is encrypted. Decrypt it with permission first."],
            )
        page_count = len(reader.pages)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(
            valid=False,
            resolved_inputs=[str(pdf_path)],
            errors=[f"Could not read PDF: {exc}"],
        )

    output = _resolve_output_path(pdf_path, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        return PreviewResult(
            valid=False,
            output_paths=[str(output)],
            resolved_inputs=[str(pdf_path)],
            errors=["Output path cannot overwrite the original PDF."],
        )

    output_exists = output.exists()
    existing_paths = [str(output)] if output_exists else []
    warnings: list[str] = []
    if output_exists and not overwrite:
        warnings.append(
            f"{output.name} already exists. Confirm overwrite or pick a different output path."
        )

    pages_str = f" ({page_count} page{'s' if page_count != 1 else ''})" if page_count is not None else ""
    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=output_exists,
        existing_paths=existing_paths,
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will convert {pdf_path.name}{pages_str} to {output.name}",
    )


def run_pdf_to_word(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_to_word(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid conversion parameters.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    overwrite = bool(params.get("overwrite", False))

    if output.exists() and not overwrite:
        raise FileExistsError(
            f"{output.name} already exists and overwrite is disabled: {output}"
        )

    output.parent.mkdir(parents=True, exist_ok=True)

    ctx.log(f"Starting PDF -> Word conversion for {pdf_path.name}")
    ctx.progress(0, 100, "Initializing pdf2docx converter...", percent=5.0)

    # Always write to a temp file in the destination folder and finalize atomically
    # so failures never leave corrupt files or destroy an existing file.
    fd, tmp_name = tempfile.mkstemp(
        prefix=".pyhacks_docx_", suffix=".docx", dir=str(output.parent)
    )
    os.close(fd)
    tmp_path = Path(tmp_name)

    worker_tid = threading.get_ident()
    handler = _ThreadJobLogHandler(ctx, worker_tid)
    handler.setFormatter(logging.Formatter("%(message)s"))

    root_logger = logging.getLogger()
    pdf2docx_logger = logging.getLogger("pdf2docx")
    prev_level = pdf2docx_logger.level
    root_logger.addHandler(handler)
    if pdf2docx_logger.level > logging.INFO or pdf2docx_logger.level == logging.NOTSET:
        pdf2docx_logger.setLevel(logging.INFO)

    converter: Converter | None = None
    try:
        converter = Converter(str(pdf_path))
        converter.convert(str(tmp_path), start=0, end=None)
        converter.close()
        converter = None

        ctx.progress(95, 100, "Finalizing Word document...", percent=95.0)

        if not overwrite:
            # Final race-safe check before moving into place
            if output.exists():
                raise FileExistsError(
                    f"{output.name} was created concurrently and overwrite is disabled."
                )
            tmp_path.rename(output)
        else:
            os.replace(tmp_path, output)
    except Exception:
        if converter is not None:
            try:
                converter.close()
            except Exception:  # noqa: BLE001
                pass
        tmp_path.unlink(missing_ok=True)
        raise
    finally:
        root_logger.removeHandler(handler)
        pdf2docx_logger.setLevel(prev_level)

    summary = f"Converted {pdf_path.name} to {output.name}"
    ctx.log(summary, level="success")
    ctx.log("Your original PDF has not been changed.")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "output_size_bytes": output.stat().st_size if output.exists() else 0,
        },
    )


PDF_TO_WORD_SPEC = ToolSpec(
    id="pdf_to_word",
    title="PDF -> Word",
    section="converters",
    description="Convert a PDF document into an editable .docx Word file alongside the original.",
    icon="FileType2",
    inputs=[
        ToolInputField(
            name="pdf_path",
            label="Source PDF File",
            type="file",
            required=True,
            description="Pick or drop a PDF file to convert into a Word document (.docx).",
            accept=["pdf"],
            inspector="pdf_info",
        ),
        ToolInputField(
            name="output_path",
            label="Output Word Path (Optional)",
            type="save_file",
            required=False,
            placeholder="Defaults to <name>_converted.docx beside the original PDF",
            accept=["docx"],
            save_default_ext="docx",
        ),
    ],
    preview_output=preview_pdf_to_word,
    runner=run_pdf_to_word,
    non_destructive_note="Original PDF is never modified. Partial files are automatically cleaned up if conversion fails.",
)

registry.register(PDF_TO_WORD_SPEC)
