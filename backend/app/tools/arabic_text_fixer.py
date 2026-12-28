from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Any

import arabic_reshaper
import ftfy
from bidi.algorithm import get_display

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def fix_arabic_text(
    text: str,
    mode: str = "pdf_extract_repair",
    normalize_nfkc: bool = True,
    fix_encoding: bool = True,
) -> str:
    result = text
    if fix_encoding:
        result = ftfy.fix_text(result)
    if normalize_nfkc:
        # Collapse Arabic Presentation Forms-A/B (FB50-FDFF, FE70-FEFF) back to standard logical Arabic letters
        result = unicodedata.normalize("NFKC", result)

    if mode == "pdf_extract_repair":
        # Reverse visual-order Arabic lines copied from PDFs back into logical RTL reading order
        fixed_lines = [get_display(line) if line.strip() else line for line in result.splitlines()]
        return "\n".join(fixed_lines)
    if mode == "reshape_visual":
        # Reshape + apply BiDi for legacy graphic/canvas apps that lack native Arabic shaping
        shaped_lines = [
            get_display(arabic_reshaper.reshape(line)) if line.strip() else line
            for line in result.splitlines()
        ]
        return "\n".join(shaped_lines)
    # "encoding_nfkc_only": already fixed encoding & presentation forms
    return result


def _resolve_output(src: Path | None, raw_output: object) -> Path | None:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix else out.with_suffix(".txt")
    if src is not None:
        return src.with_name(f"{src.stem}_fixed.txt")
    return None


def preview_arabic_text_fixer(params: dict[str, Any]) -> PreviewResult:
    raw_file = clean_path(params.get("input_file"))
    pasted = str(params.get("input_text") or "")
    mode = str(params.get("fix_mode") or "pdf_extract_repair")
    norm = bool(params.get("normalize_nfkc", True))
    enc = bool(params.get("fix_encoding", True))
    overwrite = bool(params.get("overwrite", False))

    if not raw_file and not pasted.strip():
        return PreviewResult(
            valid=False,
            errors=["Paste broken Arabic text or select a .txt / .md file to repair."],
        )

    src_path: Path | None = None
    sample_in = pasted
    if raw_file:
        src_path = Path(raw_file)
        if not src_path.is_file():
            return PreviewResult(valid=False, errors=[f"File not found: {src_path}"])
        sample_in = src_path.read_text(encoding="utf-8-sig", errors="replace")[:2000]

    fixed_sample = fix_arabic_text(sample_in, mode=mode, normalize_nfkc=norm, fix_encoding=enc)
    output = _resolve_output(src_path, params.get("output_path"))
    exists = bool(output and output.exists())
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    return PreviewResult(
        valid=True,
        output_paths=[str(output)] if output else [],
        output_exists=exists,
        existing_paths=[str(output)] if exists and output else [],
        resolved_inputs=[str(src_path)] if src_path else [],
        warnings=warnings,
        errors=[],
        summary=(
            f"Preview repaired ({len(fixed_sample)} chars) -> {output.name}"
            if output
            else f"Preview repaired ({len(fixed_sample)} chars) — click Run to log full fixed text"
        ),
        extra={"fixed_preview": fixed_sample},
    )


def run_arabic_text_fixer(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_arabic_text_fixer(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Arabic Text Fixer inputs.")

    raw_file = clean_path(params.get("input_file"))
    mode = str(params.get("fix_mode") or "pdf_extract_repair")
    norm = bool(params.get("normalize_nfkc", True))
    enc = bool(params.get("fix_encoding", True))
    overwrite = bool(params.get("overwrite", False))

    src_path = Path(raw_file) if raw_file else None
    source_text = (
        src_path.read_text(encoding="utf-8-sig", errors="replace")
        if src_path is not None
        else str(params.get("input_text") or "")
    )

    ctx.log(f"Repairing Arabic text ({len(source_text):,} chars, mode={mode})...")
    ctx.progress(35, 100, "Applying ftfy + NFKC + BiDi repair...", percent=35.0)
    fixed = fix_arabic_text(source_text, mode=mode, normalize_nfkc=norm, fix_encoding=enc)

    output = _resolve_output(src_path, params.get("output_path"))
    outputs: list[str] = []
    if output is not None:
        atomic_write_file(
            output,
            lambda tmp: tmp.write_text(fixed, encoding="utf-8-sig"),
            overwrite=overwrite,
        )
        outputs.append(str(output))
        summary = f"Saved repaired Arabic text ({len(fixed):,} chars) -> {output.name}"
    else:
        summary = f"Repaired Arabic text ({len(fixed):,} chars) — see output below"

    ctx.log("Repaired text preview:", level="info")
    ctx.log(fixed[:1500], level="success")
    return ToolResult(
        output_paths=outputs,
        summary=summary,
        metrics={"fixed_text": fixed, "char_count": len(fixed)},
    )


registry.register(
    ToolSpec(
        id="arabic_text_fixer",
        title="Arabic Text Fixer",
        section="text_utilities",
        description="Repair broken UTF-8/CP1256 mojibake (ftfy), normalize Unicode NFKC presentation forms, and fix reversed/disconnected Arabic copied from PDFs.",
        icon="Languages",
        inputs=[
            ToolInputField(
                name="fix_mode",
                label="Repair Mode",
                type="select",
                required=True,
                default="pdf_extract_repair",
                options=[
                    SelectOption(label="Fix Reversed / Disconnected PDF Copy -> Clean Logical Arabic", value="pdf_extract_repair"),
                    SelectOption(label="Repair Mojibake Encoding & NFKC Presentation Forms Only", value="encoding_nfkc_only"),
                    SelectOption(label="Reshape + Visual BiDi (For Legacy Design Apps)", value="reshape_visual"),
                ],
            ),
            ToolInputField(
                name="input_text",
                label="Paste Broken Arabic Text (Or Choose a File Below)",
                type="textarea",
                required=False,
                placeholder="Paste garbled or reversed Arabic text here...",
            ),
            ToolInputField(
                name="input_file",
                label="Or Source Text File (Optional)",
                type="file",
                required=False,
                accept=["txt", "md", "csv", "srt"],
            ),
            ToolInputField(
                name="fix_encoding",
                label="Auto-Repair Broken Encoding (ftfy)",
                type="boolean",
                required=False,
                default=True,
            ),
            ToolInputField(
                name="normalize_nfkc",
                label="Normalize Unicode NFKC Presentation Forms",
                type="boolean",
                required=False,
                default=True,
            ),
            ToolInputField(
                name="output_path",
                label="Save Repaired Text Path (Optional)",
                type="save_file",
                required=False,
                accept=["txt", "md"],
                placeholder="Optional save path (defaults beside source file if file selected)",
            ),
        ],
        preview_output=preview_arabic_text_fixer,
        runner=run_arabic_text_fixer,
    )
)
