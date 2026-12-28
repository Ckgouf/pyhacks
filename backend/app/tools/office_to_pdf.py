from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ..core.plugins import detect_ms_office_com, get_binary_path, resolve_plugin_status
from ..jobs import JobContext
from ..models import ExternalDependency, PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import clean_path, collect_files


WORD_EXTS = {".doc", ".docx", ".rtf", ".odt"}
PPT_EXTS = {".ppt", ".pptx", ".odp"}
EXCEL_EXTS = {".xls", ".xlsx", ".ods"}
OFFICE_EXTS = WORD_EXTS | PPT_EXTS | EXCEL_EXTS


def _resolve_output_dir(first_input: Path, raw_dir: object) -> Path:
    cleaned = clean_path(raw_dir)
    if cleaned:
        return Path(cleaned)
    base = first_input if first_input.is_dir() else first_input.parent
    return base / "exported_pdfs"


def preview_office_to_pdf(params: dict[str, Any]) -> PreviewResult:
    raw_inputs = params.get("inputs") or []
    overwrite = bool(params.get("overwrite", False))

    if not raw_inputs:
        return PreviewResult(
            valid=False,
            errors=["Add Word (.docx/.doc/.rtf), Excel (.xlsx/.xls), or PowerPoint (.pptx/.ppt) files or a folder."],
        )

    files, warnings, errors = collect_files(
        raw_inputs, allowed_exts=OFFICE_EXTS, natural_sort=True
    )
    if not files and not errors:
        errors.append("No supported Office or RTF files were found.")

    status = resolve_plugin_status("libreoffice")
    if not status.installed:
        errors.append(
            "Neither Microsoft Office nor LibreOffice was detected. Install LibreOffice via the button above."
        )

    first_valid = next(
        (
            Path(clean_path(p))
            for p in (raw_inputs if isinstance(raw_inputs, list) else [raw_inputs])
            if Path(clean_path(p)).exists()
        ),
        None,
    )
    if first_valid is None:
        return PreviewResult(valid=False, errors=errors or ["Input paths do not exist."])

    out_dir = _resolve_output_dir(first_valid, params.get("output_dir"))
    existing = [str(out_dir / f"{f.stem}.pdf") for f in files if (out_dir / f"{f.stem}.pdf").exists()]
    if existing and not overwrite:
        warnings.append(f"{len(existing)} PDF file(s) already exist in {out_dir.name}/.")

    engine_note = (
        f"via {status.resolved_path}" if status.installed and status.resolved_path else ""
    )
    valid = len(errors) == 0 and len(files) > 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(out_dir)],
        output_exists=len(existing) > 0,
        existing_paths=existing[:10],
        resolved_inputs=[str(f) for f in files],
        warnings=warnings,
        errors=errors,
        summary=(
            f"Will export {len(files)} Office/RTF file{'s' if len(files) != 1 else ''} to PDF {engine_note} -> {out_dir.name}/"
            if valid
            else None
        ),
    )


def _convert_with_ms_office(
    files: list[Path], out_dir: Path, overwrite: bool, ctx: JobContext
) -> list[str]:
    import comtypes
    import comtypes.client

    comtypes.CoInitialize()
    word_app = None
    ppt_app = None
    excel_app = None
    outputs: list[str] = []
    total = len(files)

    try:
        for idx, src in enumerate(files, start=1):
            target = out_dir / f"{src.stem}.pdf"
            if target.exists() and not overwrite:
                raise FileExistsError(f"Output already exists and overwrite is disabled: {target}")

            ext = src.suffix.lower()
            ctx.log(f"[{idx}/{total}] Converting {src.name} via Microsoft Office COM...")

            if ext in WORD_EXTS:
                if word_app is None:
                    word_app = comtypes.client.CreateObject("Word.Application")
                    word_app.Visible = False
                doc = word_app.Documents.Open(str(src.resolve()), ReadOnly=True)
                try:
                    doc.SaveAs(str(target.resolve()), FileFormat=17)  # wdFormatPDF
                finally:
                    doc.Close(False)
            elif ext in PPT_EXTS:
                if ppt_app is None:
                    ppt_app = comtypes.client.CreateObject("PowerPoint.Application")
                pres = ppt_app.Presentations.Open(
                    str(src.resolve()), ReadOnly=True, WithWindow=False
                )
                try:
                    pres.SaveAs(str(target.resolve()), 32)  # ppSaveAsPDF
                finally:
                    pres.Close()
            elif ext in EXCEL_EXTS:
                if excel_app is None:
                    excel_app = comtypes.client.CreateObject("Excel.Application")
                    excel_app.Visible = False
                    excel_app.DisplayAlerts = False
                wb = excel_app.Workbooks.Open(str(src.resolve()), ReadOnly=True)
                try:
                    # xlTypePDF = 0
                    wb.ExportAsFixedFormat(0, str(target.resolve()))
                finally:
                    wb.Close(False)
            else:
                raise ValueError(f"Unsupported Office extension: {ext}")

            outputs.append(str(target))
            ctx.progress(idx, total, f"Exported {target.name}", percent=10.0 + (idx / total) * 85.0)
    finally:
        for app_obj in (word_app, ppt_app, excel_app):
            if app_obj is not None:
                try:
                    app_obj.Quit()
                except Exception:  # noqa: BLE001
                    pass
        comtypes.CoUninitialize()

    return outputs


def _convert_with_libreoffice(
    soffice_exe: str,
    files: list[Path],
    out_dir: Path,
    overwrite: bool,
    ctx: JobContext,
) -> list[str]:
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    outputs: list[str] = []
    total = len(files)

    for idx, src in enumerate(files, start=1):
        target = out_dir / f"{src.stem}.pdf"
        if target.exists() and not overwrite:
            raise FileExistsError(f"Output already exists and overwrite is disabled: {target}")

        ctx.log(f"[{idx}/{total}] Converting {src.name} via LibreOffice headless...")
        with tempfile.TemporaryDirectory(prefix="pyhacks_lo_out_") as tmp_dir:
            proc = subprocess.run(
                [
                    soffice_exe,
                    "--headless",
                    "--nologo",
                    "--nodefault",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    tmp_dir,
                    str(src),
                ],
                capture_output=True,
                text=True,
                creationflags=creation_flags,
            )
            generated = Path(tmp_dir) / f"{src.stem}.pdf"
            if proc.returncode != 0 or not generated.is_file():
                raise RuntimeError(
                    f"LibreOffice failed on {src.name}: {(proc.stderr or proc.stdout).strip()}"
                )
            if not overwrite and target.exists():
                raise FileExistsError(f"Output already exists: {target}")
            shutil.move(str(generated), str(target))

        outputs.append(str(target))
        ctx.progress(idx, total, f"Exported {target.name}", percent=10.0 + (idx / total) * 85.0)

    return outputs


def run_office_to_pdf(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_office_to_pdf(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Office export settings.")

    files = [Path(p) for p in preview.resolved_inputs]
    out_dir = Path(preview.output_paths[0])
    engine_pref = str(params.get("engine") or "auto")
    overwrite = bool(params.get("overwrite", False))

    out_dir.mkdir(parents=True, exist_ok=True)
    office = detect_ms_office_com()
    soffice_exe = get_binary_path("libreoffice")

    has_needed_com = all(
        (f.suffix.lower() in WORD_EXTS and office.get("word"))
        or (f.suffix.lower() in PPT_EXTS and office.get("powerpoint"))
        or (f.suffix.lower() in EXCEL_EXTS and office.get("excel"))
        for f in files
    )

    if engine_pref == "office_com":
        if not has_needed_com:
            raise RuntimeError("Required Microsoft Office COM app (Word/PowerPoint/Excel) is not installed.")
        use_com = True
    elif engine_pref == "libreoffice":
        if not soffice_exe:
            raise RuntimeError("LibreOffice (soffice) is not installed.")
        use_com = False
    else:
        use_com = has_needed_com and os.name == "nt"

    ctx.progress(5, 100, "Starting Office / RTF -> PDF batch export...", percent=5.0)
    if use_com:
        ctx.log("Using Microsoft Office Windows COM automation.")
        outputs = _convert_with_ms_office(files, out_dir, overwrite, ctx)
        used_engine = "Microsoft Office COM"
    else:
        if not soffice_exe:
            raise RuntimeError(
                "Neither Microsoft Office COM nor LibreOffice headless was found. Install LibreOffice in Settings -> Plugins."
            )
        ctx.log(f"Using LibreOffice headless ({soffice_exe}).")
        outputs = _convert_with_libreoffice(soffice_exe, files, out_dir, overwrite, ctx)
        used_engine = "LibreOffice Headless"

    summary = f"Exported {len(outputs)} file(s) to PDF via {used_engine} -> {out_dir.name}/"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(out_dir)],
        summary=summary,
        metrics={"files_converted": len(outputs), "engine": used_engine},
    )


registry.register(
    ToolSpec(
        id="office_to_pdf",
        title="Office & RTF -> PDF (Batch)",
        section="converters",
        description="Batch-export Word (.docx/.doc), Excel (.xlsx/.xls), PowerPoint (.pptx/.ppt), and RTF files to PDF via Windows Office COM or LibreOffice headless.",
        icon="Presentation",
        dependencies=[
            ExternalDependency(
                id="libreoffice",
                name="LibreOffice / MS Office",
                binary="soffice",
                required=True,
                approx_size_mb=290,
            )
        ],
        inputs=[
            ToolInputField(
                name="inputs",
                label="Office / RTF Files or Folder",
                type="files_or_folders",
                required=True,
                accept=["docx", "doc", "xlsx", "xls", "pptx", "ppt", "rtf", "odt", "ods", "odp"],
            ),
            ToolInputField(
                name="engine",
                label="Conversion Engine",
                type="select",
                required=True,
                default="auto",
                options=[
                    SelectOption(label="Auto (MS Office COM -> LibreOffice fallback)", value="auto"),
                    SelectOption(label="Microsoft Office COM Only", value="office_com"),
                    SelectOption(label="LibreOffice Headless Only", value="libreoffice"),
                ],
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to exported_pdfs/ beside inputs",
            ),
        ],
        preview_output=preview_office_to_pdf,
        runner=run_office_to_pdf,
    )
)
