from __future__ import annotations

import os
import zipfile
from pathlib import Path
from typing import Any

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, natural_key


def _resolve_targets(mode: str, raw_inputs: list[str] | str) -> tuple[list[Path], list[str], list[str]]:
    if isinstance(raw_inputs, str):
        items = [raw_inputs] if raw_inputs.strip() else []
    else:
        items = list(raw_inputs or [])

    targets: list[Path] = []
    warnings: list[str] = []
    errors: list[str] = []

    if mode == "zip_folders":
        for raw in items:
            p = Path(clean_path(raw))
            if not p.exists():
                errors.append(f"Not found: {p}")
            elif p.is_dir():
                targets.append(p)
            else:
                errors.append(f"Expected a folder to zip, got file: {p.name}")
    else:
        for raw in items:
            p = Path(clean_path(raw))
            if not p.exists():
                errors.append(f"Not found: {p}")
            elif p.is_dir():
                zips = sorted(
                    [f for f in p.iterdir() if f.is_file() and f.suffix.lower() == ".zip"],
                    key=natural_key,
                )
                if not zips:
                    warnings.append(f"No .zip files found inside folder: {p.name}")
                targets.extend(zips)
            elif p.is_file() and p.suffix.lower() == ".zip":
                targets.append(p)
            else:
                errors.append(f"Not a .zip archive: {p.name}")

    return targets, warnings, errors


def preview_quick_zip_batch(params: dict[str, Any]) -> PreviewResult:
    mode = str(params.get("mode") or "zip_folders")
    raw_inputs = params.get("inputs") or []
    overwrite = bool(params.get("overwrite", False))

    if not raw_inputs:
        prompt = (
            "Add one or more folders to zip individually."
            if mode == "zip_folders"
            else "Add one or more .zip archives (or a folder containing .zip files)."
        )
        return PreviewResult(valid=False, errors=[prompt])

    targets, warnings, errors = _resolve_targets(mode, raw_inputs)
    if not targets and not errors:
        errors.append("No matching folders or .zip archives found.")

    if not targets:
        return PreviewResult(valid=False, errors=errors, warnings=warnings)

    custom_dir = clean_path(params.get("output_dir"))
    base_out = Path(custom_dir) if custom_dir else targets[0].parent

    planned_outputs: list[Path] = []
    for t in targets:
        out_root = Path(custom_dir) if custom_dir else t.parent
        if mode == "zip_folders":
            planned_outputs.append(out_root / f"{t.name}.zip")
        else:
            planned_outputs.append(out_root / t.stem)

    existing = [
        str(p)
        for p in planned_outputs
        if (p.is_file() or (p.is_dir() and any(p.iterdir())))
    ]
    if existing and not overwrite:
        warnings.append(f"{len(existing)} destination(s) already exist. Confirm overwrite or pick another output folder.")

    verb = "zip" if mode == "zip_folders" else "extract"
    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(p) for p in planned_outputs[:5]] if len(planned_outputs) <= 3 else [str(base_out)],
        output_exists=len(existing) > 0,
        existing_paths=existing[:10],
        resolved_inputs=[str(t) for t in targets],
        warnings=warnings,
        errors=errors,
        summary=f"Will {verb} {len(targets)} item{'s' if len(targets) != 1 else ''}" if valid else None,
    )


def _safe_extract_zip(archive: Path, dest_dir: Path) -> int:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()
    count = 0
    with zipfile.ZipFile(archive, "r") as zf:
        for member in zf.infolist():
            member_target = (dest_dir / member.filename).resolve()
            # Guard against Zip-Slip path traversal
            try:
                member_target.relative_to(dest_resolved)
            except ValueError as exc:
                raise ValueError(f"Unsafe path in archive '{archive.name}': {member.filename}") from exc
            zf.extract(member, dest_dir)
            count += 1
    return count


def run_quick_zip_batch(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_quick_zip_batch(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid zip/unzip settings.")

    mode = str(params.get("mode") or "zip_folders")
    targets = [Path(p) for p in preview.resolved_inputs]
    custom_dir = clean_path(params.get("output_dir"))
    overwrite = bool(params.get("overwrite", False))

    total = len(targets)
    outputs: list[str] = []
    ctx.log(
        f"{'Zipping' if mode == 'zip_folders' else 'Extracting'} {total} item(s)..."
    )
    ctx.progress(3, 100, "Starting batch archive operation...", percent=3.0)

    for idx, src in enumerate(targets, start=1):
        out_root = Path(custom_dir) if custom_dir else src.parent
        out_root.mkdir(parents=True, exist_ok=True)

        if mode == "zip_folders":
            zip_out = out_root / f"{src.name}.zip"

            def _make_zip(tmp: Path, folder: Path = src) -> None:
                with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    for root, _dirs, files in os.walk(folder):
                        for fname in files:
                            full = Path(root) / fname
                            arcname = full.relative_to(folder.parent)
                            zf.write(full, arcname)

            atomic_write_file(zip_out, _make_zip, overwrite=overwrite)
            outputs.append(str(zip_out))
            ctx.log(f"[{idx}/{total}] Zipped {src.name}/ -> {zip_out.name}")
        else:
            extract_dir = out_root / src.stem
            if extract_dir.exists() and any(extract_dir.iterdir()) and not overwrite:
                raise FileExistsError(
                    f"Destination folder already exists and is non-empty: {extract_dir}"
                )
            extracted_entries = _safe_extract_zip(src, extract_dir)
            outputs.append(str(extract_dir))
            ctx.log(f"[{idx}/{total}] Extracted {src.name} ({extracted_entries} entries) -> {extract_dir.name}/")

        ctx.progress(
            idx,
            total,
            f"Finished {src.name}",
            percent=5.0 + (idx / total) * 92.0,
        )

    summary = (
        f"Zipped {len(outputs)} folder(s) into individual .zip archives"
        if mode == "zip_folders"
        else f"Extracted {len(outputs)} .zip archive(s) into individual folders"
    )
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=outputs[:5] if len(outputs) <= 3 else [str(Path(outputs[0]).parent)],
        summary=summary,
        metrics={"items_processed": len(outputs), "mode": mode},
    )


registry.register(
    ToolSpec(
        id="quick_zip_batch",
        title="Quick Zip / Unzip Batch",
        section="files_cleanup",
        description="Zip each selected subfolder into its own .zip archive, or batch-extract multiple .zip files into individual named folders.",
        icon="FileArchive",
        inputs=[
            ToolInputField(
                name="mode",
                label="Operation Mode",
                type="select",
                required=True,
                default="zip_folders",
                options=[
                    SelectOption(label="Zip Each Folder -> Separate .zip", value="zip_folders"),
                    SelectOption(label="Unzip Multiple .zip -> Named Folders", value="unzip_archives"),
                ],
            ),
            ToolInputField(
                name="inputs",
                label="Folders or .zip Files",
                type="files_or_folders",
                required=True,
                accept=["zip"],
                description="Add folders to zip, or add .zip files (or a folder of .zip files) to extract.",
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to same parent folder as each input",
            ),
        ],
        preview_output=preview_quick_zip_batch,
        runner=run_quick_zip_batch,
    )
)
