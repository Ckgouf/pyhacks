from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Any

from send2trash import send2trash

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import clean_path, format_size


DEFAULT_JUNK_PATTERNS = ("Thumbs.db", ".DS_Store", "*.tmp", "*.bak", "~$*")


def _is_junk_file(filename: str, patterns: list[str]) -> str | None:
    lower = filename.lower()
    for pat in patterns:
        if fnmatch.fnmatch(lower, pat.lower()):
            return pat
    return None


def _scan_empty_and_junk(
    folder: Path, include_junk: bool, extra_patterns: str
) -> list[dict[str, Any]]:
    patterns = list(DEFAULT_JUNK_PATTERNS)
    if extra_patterns.strip():
        for tok in extra_patterns.split(","):
            t = tok.strip()
            if t and t not in patterns:
                patterns.append(t)

    items: list[dict[str, Any]] = []
    junk_paths: set[Path] = set()
    empty_dirs: set[Path] = set()

    # Walk bottom-up (topdown=False) so parent folders whose only contents are empty/junk are detected accurately
    for cur_root, dirnames, filenames in os.walk(folder, topdown=False):
        cur_path = Path(cur_root)

        remaining_files = 0
        for fname in filenames:
            fpath = cur_path / fname
            matched = _is_junk_file(fname, patterns) if include_junk else None
            if matched is not None:
                junk_paths.add(fpath)
                try:
                    sz = fpath.stat().st_size
                except OSError:
                    sz = 0
                items.append(
                    {
                        "id": str(fpath),
                        "path": str(fpath),
                        "relative_path": str(fpath.relative_to(folder)),
                        "kind": "junk_file",
                        "size_bytes": sz,
                        "reason": f"Matches junk pattern '{matched}'",
                    }
                )
            else:
                remaining_files += 1

        remaining_dirs = sum(
            1 for d in dirnames if (cur_path / d) not in empty_dirs
        )

        if cur_path != folder and remaining_files == 0 and remaining_dirs == 0:
            empty_dirs.add(cur_path)
            items.append(
                {
                    "id": str(cur_path),
                    "path": str(cur_path),
                    "relative_path": str(cur_path.relative_to(folder)),
                    "kind": "empty_folder",
                    "size_bytes": 0,
                    "reason": "Empty folder",
                }
            )

    # Sort junk files first, then deepest empty folders first
    items.sort(
        key=lambda it: (
            0 if it["kind"] == "junk_file" else 1,
            -len(Path(it["path"]).parts),
            it["relative_path"].lower(),
        )
    )
    return items


def preview_empty_junk_cleaner(params: dict[str, Any]) -> PreviewResult:
    raw_folder = clean_path(params.get("folder_path"))
    include_junk = bool(params.get("include_junk_files", True))
    extra_patterns = str(params.get("extra_patterns") or "")

    if not raw_folder:
        return PreviewResult(valid=False, errors=["Select a folder to scan for empty folders and junk files."])

    folder = Path(raw_folder)
    if not folder.is_dir():
        return PreviewResult(valid=False, errors=[f"Folder not found: {folder}"])

    items = _scan_empty_and_junk(folder, include_junk=include_junk, extra_patterns=extra_patterns)
    empty_count = sum(1 for i in items if i["kind"] == "empty_folder")
    junk_count = sum(1 for i in items if i["kind"] == "junk_file")
    total_bytes = sum(i["size_bytes"] for i in items)

    if not items:
        return PreviewResult(
            valid=False,
            output_paths=[str(folder)],
            warnings=["Folder is already clean — no empty folders or junk files detected."],
            summary="0 empty folders and 0 junk files found.",
            extra={"table_type": "cleanup", "rows": []},
        )

    return PreviewResult(
        valid=True,
        output_paths=[str(folder)],
        summary=(
            f"Dry-run preview: found {empty_count} empty folder(s) and "
            f"{junk_count} junk file(s) ({format_size(total_bytes)})"
        ),
        extra={
            "table_type": "cleanup",
            "rows": items,
            "empty_count": empty_count,
            "junk_count": junk_count,
            "total_bytes": total_bytes,
        },
    )


def run_empty_junk_cleaner(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    if not bool(params.get("dry_run_confirmed", False)):
        raise ValueError(
            "Execution blocked: review the dry-run cleanup list and confirm before moving items to Recycle Bin."
        )

    preview = preview_empty_junk_cleaner(params)
    rows = list(preview.extra.get("rows") or [])
    if not rows:
        raise ValueError("Nothing to clean.")

    selected = params.get("selected_ids")
    if isinstance(selected, list):
        selected_set = set(selected)
        rows = [r for r in rows if r["id"] in selected_set]

    if not rows:
        raise ValueError("Select at least one empty folder or junk file to clean.")

    folder = Path(clean_path(params.get("folder_path"))).resolve()
    total = len(rows)
    trashed = 0
    ctx.log(f"Sending {total} item(s) safely to the Windows Recycle Bin...")
    ctx.progress(5, 100, "Moving selected items to Recycle Bin...", percent=5.0)

    # Process files first, then deepest empty folders so children go before parents
    ordered = sorted(
        rows,
        key=lambda r: (
            0 if r["kind"] == "junk_file" else 1,
            -len(Path(r["path"]).parts),
        ),
    )

    for idx, item in enumerate(ordered, start=1):
        p = Path(item["path"])
        if not p.exists():
            continue
        try:
            p.resolve().relative_to(folder)
        except ValueError as exc:
            raise ValueError(f"Refusing to recycle path outside target folder: {p}") from exc

        # Re-check empty folders right before trashing so we never trash a folder whose junk file was unchecked
        if item["kind"] == "empty_folder" and p.is_dir():
            if any(p.iterdir()):
                ctx.log(f"Skipped non-empty folder: {item['relative_path']}", level="warning")
                continue

        send2trash(str(p))
        trashed += 1
        ctx.log(f"[{idx}/{total}] Recycled ({item['kind']}): {item['relative_path']}")
        ctx.progress(idx, total, f"Recycled {p.name}", percent=10.0 + (idx / total) * 88.0)

    summary = f"Sent {trashed} empty folder / junk item(s) to the Windows Recycle Bin"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(folder)],
        summary=summary,
        metrics={"trashed_count": trashed},
    )


registry.register(
    ToolSpec(
        id="empty_junk_cleaner",
        title="Empty Folder & Junk Cleaner",
        section="files_cleanup",
        description="Walk directories bottom-up to find empty folders and temp/junk files, preview selections, and safely send them to the Windows Recycle Bin.",
        icon="Trash2",
        ui_mode="dry_run_table",
        requires_preview_confirmation=True,
        supports_overwrite_prompt=False,
        non_destructive_note="Uses send2trash (Windows Recycle Bin) exclusively after mandatory dry-run review. Never permanently deletes files.",
        inputs=[
            ToolInputField(
                name="folder_path",
                label="Folder to Clean",
                type="folder",
                required=True,
            ),
            ToolInputField(
                name="include_junk_files",
                label="Also Flag Temp & Junk Files",
                type="boolean",
                required=False,
                default=True,
                description="Matches Thumbs.db, .DS_Store, *.tmp, *.bak, and ~$* lock files.",
            ),
            ToolInputField(
                name="extra_patterns",
                label="Additional Junk Patterns (Optional)",
                type="text",
                required=False,
                placeholder="Comma-separated glob patterns, e.g. *.log, *.cache",
                visible_when={"include_junk_files": True},
            ),
        ],
        preview_output=preview_empty_junk_cleaner,
        runner=run_empty_junk_cleaner,
    )
)
