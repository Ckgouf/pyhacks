"""Shared pure-Python helpers for PyHacks tools (sorting, safe atomic writes, path utilities)."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Callable, Iterable

from PIL import Image, ImageOps


IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
    ".heic",
    ".heif",
    ".avif",
    ".gif",
    ".psd",
}


def clean_path(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def natural_key(path: Path) -> list[int | str]:
    """Sort file2.png before file10.png."""
    return [
        int(part) if part.isdecimal() else part.lower()
        for part in re.split(r"(\d+)", path.name)
    ]


def ensure_heif_registered() -> None:
    """Register pillow-heif opener cleanly if installed."""
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except Exception:  # noqa: BLE001
        pass


def open_image_any(path: Path) -> Image.Image:
    """Open standard Pillow images, HEIF/AVIF, GIF (first frame), TIFF, BMP, and Photoshop PSD."""
    ensure_heif_registered()
    if path.suffix.lower() == ".psd":
        from psd_tools import PSDImage

        psd = PSDImage.open(str(path))
        comp = psd.composite()
        return comp.copy() if comp is not None else Image.new("RGB", (1, 1), (255, 255, 255))

    with Image.open(path) as raw:
        try:
            raw.seek(0)
        except Exception:  # noqa: BLE001
            pass
        oriented = ImageOps.exif_transpose(raw)
        return oriented.copy()


def collect_files(
    raw_inputs: list[str] | str,
    allowed_exts: set[str] | None = None,
    natural_sort: bool = True,
    exclude_paths: Iterable[Path] = (),
) -> tuple[list[Path], list[str], list[str]]:
    """Expand files and folders cleanly, returning (files, warnings, errors)."""
    if isinstance(raw_inputs, str):
        items = [raw_inputs] if raw_inputs.strip() else []
    else:
        items = list(raw_inputs or [])

    excluded = {p.resolve(strict=False) for p in exclude_paths}
    files: list[Path] = []
    warnings: list[str] = []
    errors: list[str] = []

    for raw in items:
        cleaned = clean_path(raw)
        if not cleaned:
            continue
        p = Path(cleaned)
        if not p.exists():
            errors.append(f"Path not found: {p}")
            continue
        if p.is_dir():
            found = [
                f
                for f in p.iterdir()
                if f.is_file()
                and f.resolve(strict=False) not in excluded
                and (allowed_exts is None or f.suffix.lower() in allowed_exts)
            ]
            if not found:
                warnings.append(f"No matching files found in folder: {p.name}")
                continue
            sort_key = natural_key if natural_sort else (lambda f: f.name.lower())
            files.extend(sorted(found, key=sort_key))
        elif p.is_file():
            if allowed_exts is not None and p.suffix.lower() not in allowed_exts:
                errors.append(f"Unsupported file type: {p.name}")
                continue
            if p.resolve(strict=False) in excluded:
                errors.append(f"Output file cannot overwrite input file: {p.name}")
                continue
            files.append(p)
        else:
            errors.append(f"Unsupported path: {p}")

    return files, warnings, errors


def parse_page_selection(spec: str, total_pages: int) -> list[int]:
    """Parse 1-based page specs like '1-3, 5, 8-10' into sorted unique 1-based page numbers."""
    cleaned = (spec or "").strip()
    if not cleaned:
        return list(range(1, total_pages + 1))

    pages: set[int] = set()
    for token in cleaned.split(","):
        part = token.strip()
        if not part:
            continue
        if "-" in part:
            pieces = part.split("-", 1)
            try:
                start = int(pieces[0].strip())
                end = int(pieces[1].strip())
            except ValueError as exc:
                raise ValueError(f"Invalid page range '{part}'. Use numbers like 1-3, 5.") from exc
            if start < 1 or end > total_pages or start > end:
                raise ValueError(
                    f"Page range '{part}' is out of bounds for {total_pages}-page PDF."
                )
            pages.update(range(start, end + 1))
        else:
            try:
                num = int(part)
            except ValueError as exc:
                raise ValueError(f"Invalid page number '{part}'.") from exc
            if num < 1 or num > total_pages:
                raise ValueError(
                    f"Page {num} is out of bounds for {total_pages}-page PDF."
                )
            pages.add(num)

    if not pages:
        raise ValueError("No valid pages specified.")
    return sorted(pages)


def atomic_write_file(
    output: Path,
    writer_fn: Callable[[Path], None],
    overwrite: bool = False,
) -> None:
    """Safely write to a temp file in destination dir and finalize cleanly."""
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and not overwrite:
        raise FileExistsError(
            f"Output already exists and overwrite is disabled: {output}"
        )

    fd, tmp_name = tempfile.mkstemp(
        prefix=".pyhacks_tmp_",
        suffix=output.suffix or ".tmp",
        dir=str(output.parent),
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        writer_fn(tmp_path)
        if not overwrite:
            if output.exists():
                raise FileExistsError(
                    f"Output was created concurrently and overwrite is disabled: {output}"
                )
            tmp_path.rename(output)
        else:
            os.replace(tmp_path, output)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def safe_unique_path(path: Path) -> Path:
    """Return a non-colliding sibling path (file (1).ext, etc.) if path exists."""
    if not path.exists():
        return path
    counter = 1
    while True:
        candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    value = float(num_bytes) / 1024.0
    for unit in ("KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.1f} {unit}" if value >= 10 else f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{num_bytes} B"
