from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..jobs import JobContext
from ..models import PreviewResult, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import clean_path, natural_key, safe_unique_path


CATEGORY_EXTENSIONS: dict[str, set[str]] = {
    "PDFs": {".pdf"},
    "Images": {
        ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif",
        ".avif", ".bmp", ".svg", ".ico", ".tif", ".tiff",
    },
    "Docs": {
        ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".xls", ".xlsx",
        ".csv", ".ppt", ".pptx", ".epub", ".json", ".xml",
    },
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz"},
    "Installers": {".exe", ".msi", ".msix", ".bat", ".ps1", ".dmg", ".iso", ".apk"},
    "Media": {
        ".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a",
        ".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv",
    },
}


def classify_extension(path: Path) -> str:
    ext = path.suffix.lower()
    for category, exts in CATEGORY_EXTENSIONS.items():
        if ext in exts:
            return category
    return "Other"


def preview_downloads_auto_sorter(params: dict[str, Any]) -> PreviewResult:
    raw_folder = clean_path(params.get("folder_path"))
    if not raw_folder:
        return PreviewResult(valid=False, errors=["Select a folder (e.g. Downloads) to auto-sort."])

    folder = Path(raw_folder)
    if not folder.is_dir():
        return PreviewResult(valid=False, errors=[f"Folder not found: {folder}"])

    files = sorted(
        [
            f
            for f in folder.iterdir()
            if f.is_file() and not f.name.startswith("pyhacks_sort_undo_")
        ],
        key=natural_key,
    )
    if not files:
        return PreviewResult(
            valid=False,
            errors=["No loose files found in this folder to sort."],
            output_paths=[str(folder)],
        )

    rows: list[dict[str, Any]] = []
    category_counts: dict[str, int] = {}
    for f in files:
        cat = classify_extension(f)
        category_counts[cat] = category_counts.get(cat, 0) + 1
        dest = safe_unique_path(folder / cat / f.name)
        rows.append(
            {
                "id": str(f),
                "source": str(f),
                "target": str(dest),
                "filename": f.name,
                "category": cat,
                "after_name": f"{cat}/{dest.name}",
            }
        )

    cat_summary = ", ".join(f"{k}: {v}" for k, v in sorted(category_counts.items()))
    return PreviewResult(
        valid=True,
        output_paths=[str(folder)],
        resolved_inputs=[r["source"] for r in rows],
        summary=f"Dry-run preview: {len(rows)} file(s) categorized ({cat_summary})",
        extra={
            "table_type": "sort",
            "rows": rows,
            "category_counts": category_counts,
        },
    )


def run_downloads_auto_sorter(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    if not bool(params.get("dry_run_confirmed", False)):
        raise ValueError(
            "Execution blocked: review the dry-run move preview and confirm before moving files."
        )

    preview = preview_downloads_auto_sorter(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Nothing to sort.")

    folder = Path(clean_path(params.get("folder_path")))
    rows = list(preview.extra["rows"])
    selected = params.get("selected_ids")
    if isinstance(selected, list):
        selected_set = set(selected)
        rows = [r for r in rows if r["id"] in selected_set]

    if not rows:
        raise ValueError("No files selected to sort.")

    total = len(rows)
    ctx.log(f"Sorting {total} file(s) inside {folder} ...")
    ctx.progress(5, 100, "Moving files into category folders...", percent=5.0)

    moves_log: list[dict[str, str]] = []
    for idx, row in enumerate(rows, start=1):
        src = Path(row["source"])
        if not src.exists():
            continue
        cat_dir = folder / row["category"]
        cat_dir.mkdir(parents=True, exist_ok=True)
        dst = safe_unique_path(cat_dir / src.name)
        shutil.move(str(src), str(dst))
        moves_log.append({"from": str(src), "to": str(dst), "category": row["category"]})
        ctx.log(f"[{idx}/{total}] {src.name} -> {row['category']}/{dst.name}")
        ctx.progress(idx, total, f"Moved {src.name}", percent=8.0 + (idx / total) * 85.0)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    manifest_path = folder / f"pyhacks_sort_undo_{stamp}.json"
    manifest_data = {
        "tool": "downloads_auto_sorter",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "folder": str(folder),
        "moves": moves_log,
    }
    manifest_path.write_text(
        json.dumps(manifest_data, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    ctx.log(f"Saved undo manifest: {manifest_path.name}", level="info")

    summary = f"Sorted {len(moves_log)} files into categorized folders + saved {manifest_path.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(folder), str(manifest_path)],
        summary=summary,
        metrics={
            "moved_count": len(moves_log),
            "undo_manifest": str(manifest_path),
        },
    )


registry.register(
    ToolSpec(
        id="downloads_auto_sorter",
        title="Downloads Folder Auto-Sorter",
        section="files_cleanup",
        description="Group loose files into PDFs, Images, Docs, Archives, Installers, Media, and Other subfolders with a dry-run preview and undo manifest JSON.",
        icon="FolderSync",
        ui_mode="dry_run_table",
        requires_preview_confirmation=True,
        supports_overwrite_prompt=False,
        non_destructive_note="Dry-run preview is required before moving files. Existing files are never overwritten and an undo manifest JSON is saved.",
        inputs=[
            ToolInputField(
                name="folder_path",
                label="Folder to Auto-Sort",
                type="folder",
                required=True,
                description="Only loose top-level files inside this folder are categorized.",
            ),
        ],
        preview_output=preview_downloads_auto_sorter,
        runner=run_downloads_auto_sorter,
    )
)
