from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import clean_path, format_size


def _scan_tree(
    root: Path,
    max_depth: int,
    depth: int,
    largest_files: list[dict[str, Any]],
    counter: list[int],
) -> dict[str, Any]:
    total_bytes = 0
    file_count = 0
    dir_count = 0
    children: list[dict[str, Any]] = []

    try:
        entries = list(os.scandir(root))
    except OSError:
        entries = []

    for entry in entries:
        try:
            if entry.is_symlink():
                continue
            if entry.is_file(follow_symlinks=False):
                sz = entry.stat(follow_symlinks=False).st_size
                total_bytes += sz
                file_count += 1
                counter[0] += 1
                largest_files.append(
                    {
                        "name": entry.name,
                        "path": entry.path,
                        "size_bytes": sz,
                        "kind": "file",
                    }
                )
                if depth < max_depth:
                    children.append(
                        {
                            "name": entry.name,
                            "path": entry.path,
                            "size_bytes": sz,
                            "kind": "file",
                            "file_count": 1,
                            "children": [],
                        }
                    )
            elif entry.is_dir(follow_symlinks=False):
                dir_count += 1
                sub = _scan_tree(Path(entry.path), max_depth, depth + 1, largest_files, counter)
                total_bytes += sub["size_bytes"]
                file_count += sub["file_count"]
                dir_count += sub["dir_count"]
                if depth < max_depth:
                    children.append(sub)
        except OSError:
            continue

    children.sort(key=lambda c: c["size_bytes"], reverse=True)
    return {
        "name": root.name or str(root),
        "path": str(root),
        "size_bytes": total_bytes,
        "kind": "dir",
        "file_count": file_count,
        "dir_count": dir_count,
        "children": children[:50],
    }


def preview_disk_space_analyzer(params: dict[str, Any]) -> PreviewResult:
    raw_folder = clean_path(params.get("folder_path"))
    if not raw_folder:
        return PreviewResult(valid=False, errors=["Select a folder or drive to analyze disk usage."])

    folder = Path(raw_folder)
    if not folder.is_dir():
        return PreviewResult(valid=False, errors=[f"Folder not found: {folder}"])

    return PreviewResult(
        valid=True,
        output_paths=[str(folder)],
        resolved_inputs=[str(folder)],
        summary=f"Ready to scan disk usage inside {folder} (read-only analysis)",
    )


def run_disk_space_analyzer(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_disk_space_analyzer(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid folder path.")

    folder = Path(preview.resolved_inputs[0])
    max_depth = max(1, min(6, int(params.get("max_depth") or 4)))
    top_n = max(10, min(100, int(params.get("top_files_count") or 30)))

    ctx.log(f"Scanning {folder} via recursive os.scandir (read-only)...")
    ctx.progress(15, 100, "Traversing directories...", percent=15.0)

    largest: list[dict[str, Any]] = []
    counter = [0]
    tree = _scan_tree(folder, max_depth=max_depth, depth=0, largest_files=largest, counter=counter)

    ctx.progress(85, 100, "Sorting largest folders & files...", percent=85.0)
    largest.sort(key=lambda f: f["size_bytes"], reverse=True)
    top_files = largest[:top_n]

    summary = (
        f"Scanned {tree['file_count']:,} files across {tree['dir_count']:,} folders "
        f"— Total: {format_size(tree['size_bytes'])}"
    )
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(folder)],
        summary=summary,
        metrics={
            "total_bytes": tree["size_bytes"],
            "file_count": tree["file_count"],
            "dir_count": tree["dir_count"],
            "tree": tree,
            "largest_files": top_files,
        },
    )


registry.register(
    ToolSpec(
        id="disk_space_analyzer",
        title="Disk Space Analyzer",
        section="files_cleanup",
        description="Fast read-only recursive os.scandir scan showing the largest folders and files in a sortable drill-down UI tree.",
        icon="HardDrive",
        ui_mode="disk_analyzer",
        supports_overwrite_prompt=False,
        non_destructive_note="100% read-only analysis — never modifies or deletes any files.",
        inputs=[
            ToolInputField(
                name="folder_path",
                label="Folder or Drive to Analyze",
                type="folder",
                required=True,
            ),
            ToolInputField(
                name="max_depth",
                label="Interactive Tree Depth (1-6)",
                type="integer",
                required=False,
                default=4,
                min_value=1,
                max_value=6,
            ),
            ToolInputField(
                name="top_files_count",
                label="Largest Files List Limit",
                type="integer",
                required=False,
                default=30,
                min_value=10,
                max_value=100,
            ),
        ],
        preview_output=preview_disk_space_analyzer,
        runner=run_disk_space_analyzer,
    )
)
