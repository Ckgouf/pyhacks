from __future__ import annotations

import hashlib
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from send2trash import send2trash

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import clean_path, format_size


def _sha256_file(path: Path, chunk_size: int = 131072) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _scan_duplicates(folder: Path, recursive: bool, min_size_bytes: int) -> list[dict[str, Any]]:
    # Stage 1: Group candidate files by exact byte size
    by_size: dict[int, list[Path]] = {}
    if recursive:
        for root, _dirs, files in os.walk(folder):
            for fname in files:
                p = Path(root) / fname
                try:
                    sz = p.stat().st_size
                except OSError:
                    continue
                if sz >= min_size_bytes:
                    by_size.setdefault(sz, []).append(p)
    else:
        for p in folder.iterdir():
            if not p.is_file():
                continue
            try:
                sz = p.stat().st_size
            except OSError:
                continue
            if sz >= min_size_bytes:
                by_size.setdefault(sz, []).append(p)

    # Stage 2: Hash only size-groups that contain 2+ files
    groups: list[dict[str, Any]] = []
    for size_bytes, candidates in sorted(by_size.items(), key=lambda kv: kv[0], reverse=True):
        if len(candidates) < 2:
            continue
        by_hash: dict[str, list[Path]] = {}
        for p in candidates:
            try:
                digest = _sha256_file(p)
            except OSError:
                continue
            by_hash.setdefault(digest, []).append(p)

        for digest, matches in by_hash.items():
            if len(matches) < 2:
                continue
            # Sort oldest/shortest path first so the recommended original is deterministic
            ordered = sorted(
                matches,
                key=lambda f: (f.stat().st_mtime, len(str(f)), str(f).lower()),
            )
            file_entries = []
            for idx, f in enumerate(ordered):
                st = f.stat()
                file_entries.append(
                    {
                        "path": str(f),
                        "filename": f.name,
                        "relative_path": str(f.relative_to(folder)),
                        "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                        "recommended_keep": idx == 0,
                    }
                )
            groups.append(
                {
                    "hash": digest[:16],
                    "full_hash": digest,
                    "size_bytes": size_bytes,
                    "wasted_bytes": size_bytes * (len(ordered) - 1),
                    "files": file_entries,
                }
            )

    groups.sort(key=lambda g: g["wasted_bytes"], reverse=True)
    return groups


def preview_duplicate_finder(params: dict[str, Any]) -> PreviewResult:
    raw_folder = clean_path(params.get("folder_path"))
    recursive = bool(params.get("recursive", True))
    min_size_kb = max(0, int(params.get("min_size_kb") or 0))

    if not raw_folder:
        return PreviewResult(valid=False, errors=["Select a folder to scan for duplicate files."])

    folder = Path(raw_folder)
    if not folder.is_dir():
        return PreviewResult(valid=False, errors=[f"Folder not found: {folder}"])

    groups = _scan_duplicates(folder, recursive=recursive, min_size_bytes=min_size_kb * 1024)
    total_reclaimable = sum(g["wasted_bytes"] for g in groups)
    total_duplicate_copies = sum(len(g["files"]) - 1 for g in groups)

    if not groups:
        return PreviewResult(
            valid=False,
            output_paths=[str(folder)],
            warnings=["No duplicate files were found in this folder."],
            summary="Scan complete: 0 duplicate groups found.",
            extra={
                "groups": [],
                "total_reclaimable_bytes": 0,
                "total_duplicate_copies": 0,
            },
        )

    return PreviewResult(
        valid=True,
        output_paths=[str(folder)],
        summary=(
            f"Found {len(groups)} duplicate group(s) "
            f"({total_duplicate_copies} extra copies, {format_size(total_reclaimable)} reclaimable)"
        ),
        extra={
            "groups": groups,
            "total_reclaimable_bytes": total_reclaimable,
            "total_duplicate_copies": total_duplicate_copies,
        },
    )


def run_duplicate_finder(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    if not bool(params.get("dry_run_confirmed", False)):
        raise ValueError(
            "Execution blocked: scan duplicates, review grouped matches, and confirm before moving selected copies to Recycle Bin."
        )

    raw_folder = clean_path(params.get("folder_path"))
    folder = Path(raw_folder)
    if not folder.is_dir():
        raise ValueError(f"Folder not found: {folder}")

    selected_paths = params.get("selected_paths")
    if not isinstance(selected_paths, list) or len(selected_paths) == 0:
        raise ValueError("Select at least one duplicate file copy to move to the Recycle Bin.")

    resolved_folder = folder.resolve()
    targets: list[Path] = []
    for raw in selected_paths:
        p = Path(clean_path(raw))
        if not p.is_file():
            continue
        # Ensure we only touch files inside the scanned root folder
        try:
            p.resolve().relative_to(resolved_folder)
        except ValueError as exc:
            raise ValueError(f"Refusing to remove file outside scanned folder: {p}") from exc
        targets.append(p)

    if not targets:
        raise ValueError("None of the selected duplicate files exist anymore.")

    total = len(targets)
    reclaimed = 0
    trashed = 0
    ctx.log(f"Moving {total} selected duplicate file(s) to the Windows Recycle Bin...")
    ctx.progress(5, 100, "Sending selected duplicates to Recycle Bin...", percent=5.0)

    for idx, f in enumerate(targets, start=1):
        sz = f.stat().st_size if f.exists() else 0
        send2trash(str(f))
        reclaimed += sz
        trashed += 1
        ctx.log(f"[{idx}/{total}] Sent to Recycle Bin: {f.name} ({format_size(sz)})")
        ctx.progress(idx, total, f"Recycled {f.name}", percent=10.0 + (idx / total) * 88.0)

    summary = f"Moved {trashed} duplicate file(s) ({format_size(reclaimed)}) to Windows Recycle Bin"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(folder)],
        summary=summary,
        metrics={"trashed_count": trashed, "reclaimed_bytes": reclaimed},
    )


registry.register(
    ToolSpec(
        id="duplicate_file_finder",
        title="Duplicate File Finder",
        section="files_cleanup",
        description="Find exact duplicates via fast size grouping + SHA-256 hashing, review grouped checkboxes, and move selected copies safely to the Recycle Bin.",
        icon="CopyCheck",
        ui_mode="duplicate_finder",
        requires_preview_confirmation=True,
        supports_overwrite_prompt=False,
        non_destructive_note="Files are never permanently deleted — selected duplicates are moved to the Windows Recycle Bin via send2trash.",
        inputs=[
            ToolInputField(
                name="folder_path",
                label="Folder to Scan",
                type="folder",
                required=True,
            ),
            ToolInputField(
                name="recursive",
                label="Include Subfolders",
                type="boolean",
                required=False,
                default=True,
            ),
            ToolInputField(
                name="min_size_kb",
                label="Minimum File Size (KB)",
                type="integer",
                required=False,
                default=0,
                min_value=0,
                description="Skip tiny files smaller than this size (0 = scan all sizes).",
            ),
        ],
        preview_output=preview_duplicate_finder,
        runner=run_duplicate_finder,
    )
)
