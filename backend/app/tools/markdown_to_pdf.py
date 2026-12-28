from __future__ import annotations

import html
from pathlib import Path
from typing import Any

import fitz
import markdown

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


DEFAULT_CSS = """
body {
  font-family: sans-serif;
  font-size: 11pt;
  line-height: 1.55;
  color: #18181b;
}
h1 { font-size: 20pt; margin: 0 0 10pt 0; color: #09090b; border-bottom: 1pt solid #e4e4e7; padding-bottom: 4pt; }
h2 { font-size: 15pt; margin: 16pt 0 6pt 0; color: #18181b; }
h3 { font-size: 12.5pt; margin: 12pt 0 4pt 0; color: #27272a; }
p { margin: 0 0 8pt 0; }
code { font-family: monospace; font-size: 9.5pt; background-color: #f4f4f5; padding: 1pt 3pt; }
pre { font-family: monospace; font-size: 9pt; background-color: #f4f4f5; padding: 8pt; border: 0.5pt solid #d4d4d8; white-space: pre-wrap; }
blockquote { border-left: 3pt solid #6366f1; padding-left: 10pt; margin: 8pt 0; color: #52525b; }
table { border-collapse: collapse; width: 100%; margin: 10pt 0; font-size: 9.5pt; }
th, td { border: 0.5pt solid #d4d4d8; padding: 5pt 7pt; text-align: left; }
th { background-color: #f4f4f5; font-weight: bold; }
ul, ol { margin: 0 0 8pt 16pt; }
li { margin-bottom: 3pt; }
"""

PAGE_SIZES = {
    "a4": (595.0, 842.0),
    "letter": (612.0, 792.0),
}


def _resolve_output(src: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    return src.with_name(f"{src.stem}_styled.pdf")


def preview_markdown_to_pdf(params: dict[str, Any]) -> PreviewResult:
    raw_src = clean_path(params.get("input_path"))
    overwrite = bool(params.get("overwrite", False))

    if not raw_src:
        return PreviewResult(valid=False, errors=["Select a Markdown (.md) or text (.txt) file."])

    src = Path(raw_src)
    if not src.is_file():
        return PreviewResult(valid=False, errors=[f"File not found: {src}"])
    if src.suffix.lower() not in (".md", ".markdown", ".txt"):
        return PreviewResult(valid=False, errors=["Supported input files: .md, .markdown, .txt."])

    output = _resolve_output(src, params.get("output_path"))
    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(src)],
        warnings=warnings,
        errors=[],
        summary=f"Will render {src.name} to styled PDF {output.name}",
    )


def run_markdown_to_pdf(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_markdown_to_pdf(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Markdown to PDF settings.")

    src = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    page_size_key = str(params.get("page_size") or "a4").lower()
    margin_pt = max(18.0, min(108.0, float(params.get("margin_pt") or 48)))
    overwrite = bool(params.get("overwrite", False))

    ctx.log(f"Reading {src.name} ...")
    ctx.progress(15, 100, "Converting Markdown to HTML...", percent=15.0)
    raw_text = src.read_text(encoding="utf-8-sig", errors="replace")

    if src.suffix.lower() == ".txt":
        body_html = f"<pre>{html.escape(raw_text)}</pre>"
    else:
        body_html = markdown.markdown(
            raw_text,
            extensions=["extra", "tables", "fenced_code", "sane_lists"],
        )

    full_html = f"<!doctype html><html><head><meta charset='utf-8'></head><body>{body_html}</body></html>"
    width, height = PAGE_SIZES.get(page_size_key, PAGE_SIZES["a4"])
    mediabox = fitz.Rect(0, 0, width, height)
    content_rect = fitz.Rect(margin_pt, margin_pt, width - margin_pt, height - margin_pt)

    ctx.log(f"Laying out styled pages via PyMuPDF Story API ({page_size_key.upper()})...")
    ctx.progress(50, 100, "Rendering PDF pages...", percent=50.0)

    pages_written = 0

    def _render(tmp: Path) -> None:
        nonlocal pages_written
        story = fitz.Story(html=full_html, user_css=DEFAULT_CSS)
        writer = fitz.DocumentWriter(str(tmp))
        try:
            more = True
            while more:
                dev = writer.begin_page(mediabox)
                more, _filled = story.place(content_rect)
                story.draw(dev)
                writer.end_page()
                pages_written += 1
        finally:
            writer.close()

    atomic_write_file(output, _render, overwrite=overwrite)

    summary = f"Rendered {src.name} ({pages_written} page{'s' if pages_written != 1 else ''}) -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "pages": pages_written,
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="markdown_to_pdf",
        title="Markdown / Text -> Styled PDF",
        section="converters",
        description="Convert .md or .txt files to HTML via markdown and render clean multi-page styled PDFs with PyMuPDF Story.",
        icon="FileCode2",
        inputs=[
            ToolInputField(
                name="input_path",
                label="Source Markdown / Text File",
                type="file",
                required=True,
                accept=["md", "markdown", "txt"],
            ),
            ToolInputField(
                name="page_size",
                label="Page Size",
                type="select",
                required=True,
                default="a4",
                options=[
                    SelectOption(label="A4 (210 x 297 mm)", value="a4"),
                    SelectOption(label="US Letter (8.5 x 11 in)", value="letter"),
                ],
            ),
            ToolInputField(
                name="margin_pt",
                label="Page Margin (pt)",
                type="integer",
                required=False,
                default=48,
                min_value=18,
                max_value=108,
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_styled.pdf beside the input",
            ),
        ],
        preview_output=preview_markdown_to_pdf,
        runner=run_markdown_to_pdf,
    )
)
