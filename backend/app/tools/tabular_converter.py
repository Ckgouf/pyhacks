from __future__ import annotations

import csv
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


TABULAR_EXTS = {".csv", ".xlsx", ".json"}


def _resolve_output(src: Path, target_format: str, raw_output: object) -> Path:
    ext = f".{target_format.lower().lstrip('.')}"
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ext else out.with_suffix(ext)
    return src.with_name(f"{src.stem}_converted{ext}")


def _json_safe(val: Any) -> Any:
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    return val


def _cell_safe(val: Any) -> Any:
    if val is None or isinstance(val, (str, int, float, bool, datetime, date)):
        return val
    return json.dumps(val, ensure_ascii=False)


def _read_table(src: Path, sheet_name: str | None = None) -> tuple[list[str], list[list[Any]]]:
    ext = src.suffix.lower()

    if ext == ".csv":
        text: str | None = None
        for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
            try:
                text = src.read_text(encoding=enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            text = src.read_text(encoding="utf-8", errors="replace")

        lines = text.splitlines()
        if not lines:
            return [], []
        reader = csv.reader(lines)
        all_rows = list(reader)
        if not all_rows:
            return [], []
        headers = [str(h) for h in all_rows[0]]
        data_rows: list[list[Any]] = []
        for row in all_rows[1:]:
            if len(row) < len(headers):
                row = row + [""] * (len(headers) - len(row))
            elif len(row) > len(headers):
                headers.extend(f"column_{i + 1}" for i in range(len(headers), len(row)))
            data_rows.append(row)
        return headers, data_rows

    if ext == ".xlsx":
        wb = load_workbook(str(src), read_only=True, data_only=True)
        try:
            if sheet_name and sheet_name.strip():
                if sheet_name.strip() not in wb.sheetnames:
                    raise ValueError(
                        f"Sheet '{sheet_name.strip()}' not found. Available: {', '.join(wb.sheetnames)}"
                    )
                ws = wb[sheet_name.strip()]
            else:
                ws = wb.active
            raw_rows = [list(r) for r in ws.iter_rows(values_only=True)]
        finally:
            wb.close()

        # Trim trailing completely-empty rows
        while raw_rows and all(v is None or v == "" for v in raw_rows[-1]):
            raw_rows.pop()
        if not raw_rows:
            return [], []

        headers = [
            str(h) if h is not None and str(h).strip() else f"column_{i + 1}"
            for i, h in enumerate(raw_rows[0])
        ]
        data_rows = []
        for r in raw_rows[1:]:
            padded = list(r[: len(headers)])
            if len(padded) < len(headers):
                padded.extend([None] * (len(headers) - len(padded)))
            data_rows.append(padded)
        return headers, data_rows

    if ext == ".json":
        raw_text = src.read_text(encoding="utf-8-sig").strip()
        if not raw_text:
            return [], []
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            parsed = [json.loads(line) for line in raw_text.splitlines() if line.strip()]

        if isinstance(parsed, dict):
            # Support columnar dict {col: [vals]} or single record {k: v}
            if parsed and all(isinstance(v, list) for v in parsed.values()):
                headers = [str(k) for k in parsed.keys()]
                max_len = max((len(v) for v in parsed.values()), default=0)
                data_rows = [
                    [parsed[h][i] if i < len(parsed[h]) else None for h in headers]
                    for i in range(max_len)
                ]
                return headers, data_rows
            records = [parsed]
        elif isinstance(parsed, list):
            records = parsed
        else:
            raise ValueError("JSON must be a list of objects, NDJSON lines, or a JSON object.")

        if not records:
            return [], []
        if isinstance(records[0], dict):
            headers: list[str] = []
            seen: set[str] = set()
            for rec in records:
                if isinstance(rec, dict):
                    for k in rec.keys():
                        ks = str(k)
                        if ks not in seen:
                            seen.add(ks)
                            headers.append(ks)
            data_rows = [
                [rec.get(h) if isinstance(rec, dict) else None for h in headers]
                for rec in records
            ]
            return headers, data_rows
        if isinstance(records[0], list):
            headers = [str(h) for h in records[0]]
            return headers, [list(r) for r in records[1:]]
        return ["value"], [[v] for v in records]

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
    headers, data_rows = _read_table(src, sheet_name=sheet_name)

    rows, cols = len(data_rows), len(headers)
    ctx.log(f"Loaded table: {rows:,} rows x {cols} columns")
    ctx.progress(55, 100, f"Writing {target_format.upper()} output...", percent=55.0)

    def _write(tmp: Path) -> None:
        if target_format == "csv":
            # Enforce utf-8-sig BOM so Arabic & international Unicode opens cleanly in Excel
            with tmp.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                if headers:
                    writer.writerow(headers)
                for row in data_rows:
                    writer.writerow(["" if v is None else _json_safe(v) for v in row])
        elif target_format == "xlsx":
            wb = Workbook()
            ws = wb.active
            ws.title = (sheet_name or "Sheet1")[:31]
            if headers:
                ws.append(headers)
            for row in data_rows:
                ws.append([_cell_safe(v) for v in row])
            wb.save(str(tmp))
            wb.close()
        elif target_format == "json":
            records = [
                {headers[i]: _json_safe(row[i] if i < len(row) else None) for i in range(len(headers))}
                for row in data_rows
            ]
            tmp.write_text(
                json.dumps(records, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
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
                accept=["csv", "xlsx", "json"],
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
