from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


TABULAR_EXTS = {".csv", ".xlsx", ".xls", ".json"}


def _resolve_output(src: Path, target_format: str, raw_output: object) -> Path:
    ext = f".{target_format.lower().lstrip('.')}"
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ext else out.with_suffix(ext)
    return src.with_name(f"{src.stem}_converted{ext}")


def _read_dataframe(src: Path, sheet_name: str | None = None) -> pd.DataFrame:
    ext = src.suffix.lower()
    if ext == ".csv":
        for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
            try:
                return pd.read_csv(src, encoding=enc)
            except UnicodeDecodeError:
                continue
        return pd.read_csv(src)
    if ext in (".xlsx", ".xls"):
        sheet: str | int = sheet_name.strip() if sheet_name and sheet_name.strip() else 0
        return pd.read_excel(src, sheet_name=sheet, engine="openpyxl" if ext == ".xlsx" else None)
    if ext == ".json":
        try:
            return pd.read_json(src, encoding="utf-8")
        except ValueError:
            return pd.read_json(src, encoding="utf-8", lines=True)
    raise ValueError(f"Unsupported tabular format: {ext}")


def preview_tabular_converter(params: dict[str, Any]) -> PreviewResult:
    raw_src = clean_path(params.get("input_path"))
    target_format = str(params.get("target_format") or "xlsx").lower()
    overwrite = bool(params.get("overwrite", False))

    if not raw_src:
        return PreviewResult(valid=False, errors=["Select a CSV, Excel (.xlsx), or JSON file."])

    src = Path(raw_src)
    if not src.is_file():
        return PreviewResult(valid=False, errors=[f"File not found: {src}"])
    if src.suffix.lower() not in TABULAR_EXTS:
        return PreviewResult(valid=False, errors=["Supported input files: .csv, .xlsx, .json."])

    output = _resolve_output(src, target_format, params.get("output_path"))
    if output.resolve(strict=False) == src.resolve(strict=False):
        return PreviewResult(
            valid=False,
            output_paths=[str(output)],
            resolved_inputs=[str(src)],
            errors=["Output path cannot overwrite the original input file."],
        )

    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    extra_note = " (UTF-8 with BOM for Arabic/Excel safety)" if target_format == "csv" else ""
    return PreviewResult(
        valid=True,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(src)],
        warnings=warnings,
        errors=[],
        summary=f"Will convert {src.name} -> {output.name}{extra_note}",
    )


def run_tabular_converter(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_tabular_converter(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid tabular conversion settings.")

    src = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    target_format = str(params.get("target_format") or "xlsx").lower()
    sheet_name = str(params.get("sheet_name") or "").strip() or None
    overwrite = bool(params.get("overwrite", False))

    ctx.log(f"Reading {src.name} ...")
    ctx.progress(15, 100, f"Loading {src.name}...", percent=15.0)
    df = _read_dataframe(src, sheet_name=sheet_name)

    rows, cols = df.shape
    ctx.log(f"Loaded table: {rows:,} rows x {cols} columns")
    ctx.progress(55, 100, f"Writing {target_format.upper()} output...", percent=55.0)

    def _write(tmp: Path) -> None:
        if target_format == "csv":
            # Enforce utf-8-sig BOM so Arabic & international Unicode opens cleanly in Excel
            df.to_csv(tmp, index=False, encoding="utf-8-sig")
        elif target_format == "xlsx":
            df.to_excel(
                tmp,
                index=False,
                sheet_name=(sheet_name or "Sheet1")[:31],
                engine="openpyxl",
            )
        elif target_format == "json":
            df.to_json(tmp, orient="records", force_ascii=False, indent=2)
        else:
            raise ValueError(f"Unsupported target format: {target_format}")

    atomic_write_file(output, _write, overwrite=overwrite)

    summary = f"Converted {src.name} ({rows:,} rows x {cols} cols) -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "rows": int(rows),
            "columns": int(cols),
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="tabular_converter",
        title="CSV <-> Excel <-> JSON",
        section="converters",
        description="Convert cleanly between CSV, Excel (.xlsx), and JSON with UTF-8-SIG BOM export so Arabic and Unicode text open cleanly in Excel.",
        icon="Table",
        inputs=[
            ToolInputField(
                name="input_path",
                label="Source Data File",
                type="file",
                required=True,
                accept=["csv", "xlsx", "xls", "json"],
            ),
            ToolInputField(
                name="target_format",
                label="Target Format",
                type="select",
                required=True,
                default="xlsx",
                options=[
                    SelectOption(label="Excel Workbook (.xlsx)", value="xlsx"),
                    SelectOption(label="CSV — Excel UTF-8-SIG (.csv)", value="csv"),
                    SelectOption(label="JSON Records (.json)", value="json"),
                ],
            ),
            ToolInputField(
                name="sheet_name",
                label="Excel Sheet Name (Optional)",
                type="text",
                required=False,
                placeholder="Defaults to first sheet on read / Sheet1 on write",
            ),
            ToolInputField(
                name="output_path",
                label="Output File Path (Optional)",
                type="save_file",
                required=False,
                accept=["xlsx", "csv", "json"],
                placeholder="Defaults to <name>_converted.<ext> beside the original",
            ),
        ],
        preview_output=preview_tabular_converter,
        runner=run_tabular_converter,
    )
)
