from __future__ import annotations

import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import clean_path, natural_key


def _compute_rename_plan(params: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    raw_folder = clean_path(params.get("folder_path"))
    if not raw_folder:
        return [], [], ["Select a folder containing files to rename."]

    folder = Path(raw_folder)
    if not folder.is_dir():
        return [], [], [f"Folder not found: {folder}"]

    ext_filter = str(params.get("extension_filter") or "").strip().lower()
    allowed_exts = (
        {f".{e.strip().lstrip('.')}" for e in ext_filter.split(",") if e.strip()}
        if ext_filter
        else None
    )

    files = sorted(
        [
            f
            for f in folder.iterdir()
            if f.is_file()
            and (allowed_exts is None or f.suffix.lower() in allowed_exts)
        ],
        key=natural_key,
    )
    if not files:
        return [], [], ["No matching files found in the selected folder."]

    find_text = str(params.get("find_text") or "")
    replace_text = str(params.get("replace_text") or "")
    use_regex = bool(params.get("use_regex", False))
    prefix = str(params.get("prefix") or "")
    suffix = str(params.get("suffix") or "")
    prepend_date = bool(params.get("prepend_date", False))
    sequential = bool(params.get("sequential_numbering", False))
    start_num = int(params.get("start_number") or 1)
    pad_digits = max(1, min(6, int(params.get("pad_digits") or 3)))

    compiled_regex: re.Pattern[str] | None = None
    if find_text and use_regex:
        try:
            compiled_regex = re.compile(find_text)
        except re.error as exc:
            return [], [], [f"Invalid regex pattern: {exc}"]

    warnings: list[str] = []
    errors: list[str] = []
    rows: list[dict[str, Any]] = []
    target_counts: dict[str, int] = {}

    for idx, f in enumerate(files):
        stem = f.stem
        ext = f.suffix

        if find_text:
            if compiled_regex is not None:
                stem = compiled_regex.sub(replace_text, stem)
            else:
                stem = stem.replace(find_text, replace_text)

        date_part = ""
        if prepend_date:
            dt = datetime.fromtimestamp(f.stat().st_mtime)
            date_part = dt.strftime("%Y-%m-%d_")

        seq_part = f"_{str(start_num + idx).zfill(pad_digits)}" if sequential else ""
        new_name = f"{date_part}{prefix}{stem}{suffix}{seq_part}{ext}"
        new_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", new_name)
        target = folder / new_name

        key = str(target).lower()
        target_counts[key] = target_counts.get(key, 0) + 1

        rows.append(
            {
                "id": str(f),
                "source": str(f),
                "target": str(target),
                "before_name": f.name,
                "after_name": new_name,
                "changed": f.name != new_name,
                "conflict": False,
            }
        )

    existing_non_source = {
        str(p).lower()
        for p in folder.iterdir()
        if p.is_file() and str(p) not in {r["source"] for r in rows}
    }

    conflict_count = 0
    for row in rows:
        tkey = row["target"].lower()
        if target_counts.get(tkey, 0) > 1 or (
            row["changed"] and tkey in existing_non_source
        ):
            row["conflict"] = True
            conflict_count += 1

    if conflict_count > 0:
        errors.append(
            f"{conflict_count} filename collision(s) detected in preview — adjust rules or enable sequential numbering."
        )

    changed_count = sum(1 for r in rows if r["changed"])
    if changed_count == 0 and not errors:
        warnings.append("No filenames would change with the current rules.")

    return rows, warnings, errors


def preview_smart_bulk_renamer(params: dict[str, Any]) -> PreviewResult:
    rows, warnings, errors = _compute_rename_plan(params)
    changed_rows = [r for r in rows if r["changed"]]
    valid = len(errors) == 0 and len(changed_rows) > 0

    return PreviewResult(
        valid=valid,
        output_paths=[clean_path(params.get("folder_path"))] if clean_path(params.get("folder_path")) else [],
        resolved_inputs=[r["source"] for r in changed_rows],
        warnings=warnings,
        errors=errors,
        summary=(
            f"Dry-run preview: {len(changed_rows)} of {len(rows)} files will be renamed"
            if rows
            else None
        ),
        extra={
            "table_type": "rename",
            "columns": ["Before", "After", "Status"],
            "rows": rows,
            "changed_count": len(changed_rows),
            "total_count": len(rows),
        },
    )


def run_smart_bulk_renamer(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    if not bool(params.get("dry_run_confirmed", False)):
        raise ValueError(
            "Execution blocked: review the dry-run before/after preview table and confirm before applying renames."
        )

    preview = preview_smart_bulk_renamer(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Nothing to rename or filename conflict exists.")

    rows = [r for r in preview.extra["rows"] if r["changed"]]
    selected = params.get("selected_ids")
    if isinstance(selected, list):
        selected_set = set(selected)
        rows = [r for r in rows if r["id"] in selected_set]

    if not rows:
        raise ValueError("No files selected for renaming.")

    total = len(rows)
    ctx.log(f"Applying {total} file rename(s) using safe two-phase swap...")
    ctx.progress(5, 100, "Staging temporary renames...", percent=5.0)

    # Two-phase rename prevents collisions when swapping names (e.g., 1->2, 2->3)
    staged: list[tuple[Path, Path, str, str]] = []
    token = uuid.uuid4().hex[:8]
    try:
        for idx, r in enumerate(rows, start=1):
            src = Path(r["source"])
            dst = Path(r["target"])
            tmp = src.with_name(f".pyhacks_ren_{token}_{idx}{src.suffix}")
            src.rename(tmp)
            staged.append((tmp, dst, r["before_name"], r["after_name"]))
            ctx.progress(idx, total, f"Staged {r['before_name']}", percent=5.0 + (idx / total) * 40.0)

        for idx, (tmp, dst, before, after) in enumerate(staged, start=1):
            if dst.exists():
                raise FileExistsError(f"Refusing to overwrite existing file: {dst}")
            tmp.rename(dst)
            ctx.log(f"[{idx}/{total}] {before} -> {after}")
            ctx.progress(idx, total, f"Renamed -> {after}", percent=45.0 + (idx / total) * 52.0)
    except Exception:
        # Best-effort rollback of any still-staged temp files
        for tmp, _dst, before, _after in staged:
            if tmp.exists():
                orig = tmp.with_name(before)
                if not orig.exists():
                    try:
                        tmp.rename(orig)
                    except OSError:
                        pass
        raise

    folder = clean_path(params.get("folder_path"))
    summary = f"Renamed {total} file{'s' if total != 1 else ''} in {Path(folder).name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[folder],
        summary=summary,
        metrics={"renamed_count": total},
    )


registry.register(
    ToolSpec(
        id="smart_bulk_renamer",
        title="Smart Bulk Renamer",
        section="files_cleanup",
        description="Rename files with prefix/suffix, find/replace (regex), date prepending, and sequential numbering — with a mandatory before/after preview table.",
        icon="FilePenLine",
        ui_mode="dry_run_table",
        requires_preview_confirmation=True,
        supports_overwrite_prompt=False,
        non_destructive_note="Dry-run preview is required before any rename is applied. Collisions are blocked automatically.",
        inputs=[
            ToolInputField(
                name="folder_path",
                label="Target Folder",
                type="folder",
                required=True,
            ),
            ToolInputField(
                name="extension_filter",
                label="Filter Extensions (Optional)",
                type="text",
                required=False,
                placeholder="Blank = all files, or e.g. jpg, png, pdf",
            ),
            ToolInputField(
                name="prefix",
                label="Add Prefix",
                type="text",
                required=False,
                placeholder="e.g. Vacation_",
            ),
            ToolInputField(
                name="suffix",
                label="Add Suffix (before extension)",
                type="text",
                required=False,
                placeholder="e.g. _final",
            ),
            ToolInputField(
                name="find_text",
                label="Find Text / Regex",
                type="text",
                required=False,
                placeholder="Text or regular expression to replace",
            ),
            ToolInputField(
                name="replace_text",
                label="Replace With",
                type="text",
                required=False,
                placeholder="Replacement text (leave blank to delete match)",
            ),
            ToolInputField(
                name="use_regex",
                label="Use Regular Expression",
                type="boolean",
                required=False,
                default=False,
            ),
            ToolInputField(
                name="prepend_date",
                label="Prepend Modified Date (YYYY-MM-DD_)",
                type="boolean",
                required=False,
                default=False,
            ),
            ToolInputField(
                name="sequential_numbering",
                label="Append Sequential Numbering",
                type="boolean",
                required=False,
                default=False,
            ),
            ToolInputField(
                name="start_number",
                label="Start Number",
                type="integer",
                required=False,
                default=1,
                min_value=0,
                visible_when={"sequential_numbering": True},
            ),
            ToolInputField(
                name="pad_digits",
                label="Zero-Pad Digits",
                type="integer",
                required=False,
                default=3,
                min_value=1,
                max_value=6,
                visible_when={"sequential_numbering": True},
            ),
        ],
        preview_output=preview_smart_bulk_renamer,
        runner=run_smart_bulk_renamer,
    )
)
