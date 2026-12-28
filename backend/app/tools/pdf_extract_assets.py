from __future__ import annotations

from pathlib import Path
from typing import Any

import fitz

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def preview_pdf_extract_assets(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    mode = str(params.get("extract_mode") or "both")
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file to inspect."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PreviewResult(
                    valid=False,
                    errors=["This PDF is encrypted. Unlock it first."],
                )
            total_pages = len(doc)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    base_out = Path(clean_path(params.get("output_dir"))) if clean_path(params.get("output_dir")) else pdf_path.parent
    text_out = base_out / f"{pdf_path.stem}_extracted.txt"
    images_dir = base_out / f"{pdf_path.stem}_extracted_images"

    outputs: list[str] = []
    existing: list[str] = []
    if mode in ("text", "both"):
        outputs.append(str(text_out))
        if text_out.exists():
            existing.append(str(text_out))
    if mode in ("images", "both"):
        outputs.append(str(images_dir))
        if images_dir.exists() and any(images_dir.iterdir()):
            existing.append(str(images_dir))

    warnings: list[str] = []
    if existing and not overwrite:
        warnings.append("Some extraction outputs already exist. Confirm overwrite or pick another output folder.")

    return PreviewResult(
        valid=True,
        output_paths=outputs,
        output_exists=len(existing) > 0,
        existing_paths=existing,
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=[],
        summary=f"Will extract {mode} from {pdf_path.name} ({total_pages} pages)",
    )


def run_pdf_extract_assets(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_extract_assets(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid asset extraction settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    mode = str(params.get("extract_mode") or "both")
    overwrite = bool(params.get("overwrite", False))
    base_out = Path(clean_path(params.get("output_dir"))) if clean_path(params.get("output_dir")) else pdf_path.parent
    text_out = base_out / f"{pdf_path.stem}_extracted.txt"
    images_dir = base_out / f"{pdf_path.stem}_extracted_images"

    outputs: list[str] = []
    total_chars = 0
    images_exported = 0

    with fitz.open(str(pdf_path)) as doc:
        total_pages = len(doc)
        ctx.log(f"Scanning {pdf_path.name} ({total_pages} pages) in '{mode}' mode...")
        ctx.progress(5, 100, "Scanning PDF...", percent=5.0)

        text_chunks: list[str] = []
        seen_xrefs: set[int] = set()

        if mode in ("images", "both"):
            images_dir.mkdir(parents=True, exist_ok=True)

        for page_idx, page in enumerate(doc, start=1):
            if mode in ("text", "both"):
                page_text = page.get_text("text")
                total_chars += len(page_text)
                text_chunks.append(
                    f"=== Page {page_idx} of {total_pages} ===\n{page_text.rstrip()}\n"
                )

            if mode in ("images", "both"):
                page_imgs = page.get_images(full=True)
                for img_n, info in enumerate(page_imgs, start=1):
                    xref = info[0]
                    if xref in seen_xrefs:
                        continue
                    seen_xrefs.add(xref)
                    extracted = doc.extract_image(xref)
                    if not extracted or not extracted.get("image"):
                        continue
                    ext = extracted.get("ext", "png")
                    img_path = images_dir / f"{pdf_path.stem}_p{page_idx:03d}_img{img_n:03d}.{ext}"
                    atomic_write_file(
                        img_path,
                        lambda tmp, data=extracted["image"]: tmp.write_bytes(data),
                        overwrite=overwrite,
                    )
                    images_exported += 1
                    ctx.log(f"Exported embedded image: {img_path.name}")

            ctx.progress(
                page_idx,
                total_pages,
                f"Processed page {page_idx}/{total_pages}",
                percent=8.0 + (page_idx / max(total_pages, 1)) * 84.0,
            )

        if mode in ("text", "both"):
            joined = "\n".join(text_chunks)
            atomic_write_file(
                text_out,
                lambda tmp: tmp.write_text(joined, encoding="utf-8"),
                overwrite=overwrite,
            )
            outputs.append(str(text_out))
            ctx.log(f"Saved extracted text ({total_chars:,} chars) -> {text_out.name}")

        if mode in ("images", "both"):
            outputs.append(str(images_dir))
            if images_exported == 0:
                ctx.log("No embedded images were found in this PDF.", level="warning")

    parts = []
    if mode in ("text", "both"):
        parts.append(f"{total_chars:,} characters of text")
    if mode in ("images", "both"):
        parts.append(f"{images_exported} embedded image(s)")
    summary = f"Extracted {' and '.join(parts)} from {pdf_path.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=outputs,
        summary=summary,
        metrics={
            "characters_extracted": total_chars,
            "images_exported": images_exported,
            "pages": total_pages,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_extract_assets",
        title="Extract Images & Text",
        section="pdf_lifehacks",
        description="Dump raw UTF-8 text to a .txt file and/or export all embedded images from a PDF into a dedicated subfolder.",
        icon="FileOutput",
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
                name="extract_mode",
                label="What to Extract",
                type="select",
                required=True,
                default="both",
                options=[
                    SelectOption(label="Both Text & Embedded Images", value="both"),
                    SelectOption(label="Raw Text Only (.txt)", value="text"),
                    SelectOption(label="Embedded Images Only (Folder)", value="images"),
                ],
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to same folder as the source PDF",
            ),
        ],
        preview_output=preview_pdf_extract_assets,
        runner=run_pdf_extract_assets,
    )
)
