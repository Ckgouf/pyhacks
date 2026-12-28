from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ..core.plugins import get_binary_path
from ..jobs import JobContext
from ..models import ExternalDependency, PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import clean_path


VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv", ".m4v"}
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")


def _hms_to_seconds(h: str, m: str, s: str) -> float:
    return int(h) * 3600.0 + int(m) * 60.0 + float(s)


def _resolve_output(src: Path, output_format: str, raw_output: object) -> Path:
    ext = f".{output_format.lower().lstrip('.')}"
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ext else out.with_suffix(ext)
    return src.with_name(f"{src.stem}_converted{ext}")


def preview_video_to_media(params: dict[str, Any]) -> PreviewResult:
    raw_src = clean_path(params.get("video_path"))
    output_format = str(params.get("output_format") or "mp3").lower()
    overwrite = bool(params.get("overwrite", False))

    if not raw_src:
        return PreviewResult(valid=False, errors=["Select a video file to convert."])

    src = Path(raw_src)
    if not src.is_file():
        return PreviewResult(valid=False, errors=[f"Video file not found: {src}"])
    if src.suffix.lower() not in VIDEO_EXTS:
        return PreviewResult(valid=False, errors=[f"Unsupported video file: {src.name}"])

    errors: list[str] = []
    if not get_binary_path("ffmpeg"):
        errors.append("FFmpeg plugin is not installed. Use the Install FFmpeg button above.")

    output = _resolve_output(src, output_format, params.get("output_path"))
    if output.resolve(strict=False) == src.resolve(strict=False):
        errors.append("Output path cannot overwrite the original video file.")

    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(src)],
        warnings=warnings,
        errors=errors,
        summary=f"Will convert {src.name} -> {output.name}" if valid else None,
    )


def run_video_to_media(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_video_to_media(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Video conversion settings.")

    ffmpeg_exe = get_binary_path("ffmpeg")
    if not ffmpeg_exe:
        raise RuntimeError("FFmpeg is not installed. Install it from Settings -> Plugins.")

    src = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    output_format = str(params.get("output_format") or "mp3").lower()
    overwrite = bool(params.get("overwrite", False))

    if output.exists() and not overwrite:
        raise FileExistsError(f"Output already exists and overwrite is disabled: {output}")

    output.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".pyhacks_ffmpeg_", suffix=output.suffix, dir=str(output.parent)
    )
    os.close(fd)
    tmp_path = Path(tmp_name)

    cmd: list[str] = [ffmpeg_exe, "-y", "-hide_banner"]

    start_sec = str(params.get("start_seconds") or "").strip()
    duration_sec = str(params.get("duration_seconds") or "").strip()
    if start_sec:
        cmd.extend(["-ss", start_sec])

    cmd.extend(["-i", str(src)])

    if duration_sec:
        cmd.extend(["-t", duration_sec])

    if output_format == "mp3":
        bitrate = str(params.get("mp3_bitrate") or "192k")
        cmd.extend(["-vn", "-codec:a", "libmp3lame", "-b:a", bitrate, str(tmp_path)])
    else:
        fps = max(5, min(30, int(params.get("gif_fps") or 12)))
        width = max(160, min(1280, int(params.get("gif_width") or 480)))
        vf = (
            f"fps={fps},scale={width}:-1:flags=lanczos,"
            "split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"
        )
        cmd.extend(["-vf", vf, "-loop", "0", str(tmp_path)])

    ctx.log(f"Running FFmpeg ({output_format.upper()}) on {src.name} ...")
    ctx.progress(2, 100, "Launching FFmpeg...", percent=2.0)

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    total_duration = float(duration_sec) if duration_sec else 0.0
    stderr_tail: list[str] = []

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creation_flags,
        )
        assert proc.stderr is not None
        for raw_line in proc.stderr:
            line = raw_line.strip()
            if not line:
                continue
            stderr_tail.append(line)
            if len(stderr_tail) > 25:
                stderr_tail.pop(0)

            if total_duration <= 0:
                dm = _DURATION_RE.search(line)
                if dm:
                    total_duration = _hms_to_seconds(*dm.groups())
                    ctx.log(f"Detected media duration: {total_duration:.1f}s")

            tm = _TIME_RE.search(line)
            if tm and total_duration > 0:
                cur_sec = _hms_to_seconds(*tm.groups())
                pct = min(96.0, max(5.0, (cur_sec / total_duration) * 95.0))
                ctx.progress(
                    int(cur_sec),
                    int(total_duration),
                    f"Encoding {cur_sec:.1f}s / {total_duration:.1f}s",
                    percent=pct,
                )

        rc = proc.wait()
        if rc != 0:
            detail = " | ".join(stderr_tail[-4:]) if stderr_tail else f"exit code {rc}"
            raise RuntimeError(f"FFmpeg failed: {detail}")

        if not overwrite and output.exists():
            raise FileExistsError(f"Output created concurrently: {output}")
        os.replace(tmp_path, output)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    summary = f"Converted {src.name} -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "format": output_format,
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="video_to_media",
        title="Video -> Audio (MP3) / GIF",
        section="converters",
        description="Extract MP3 audio (selectable bitrate) or generate high-quality palette-optimized GIF clips using on-demand FFmpeg.",
        icon="Film",
        dependencies=[
            ExternalDependency(
                id="ffmpeg",
                name="FFmpeg",
                binary="ffmpeg",
                required=True,
                approx_size_mb=95,
            )
        ],
        inputs=[
            ToolInputField(
                name="video_path",
                label="Source Video File",
                type="file",
                required=True,
                accept=["mp4", "mkv", "avi", "mov", "webm", "wmv", "m4v"],
            ),
            ToolInputField(
                name="output_format",
                label="Output Format",
                type="select",
                required=True,
                default="mp3",
                options=[
                    SelectOption(label="MP3 Audio (.mp3)", value="mp3"),
                    SelectOption(label="Animated GIF (.gif)", value="gif"),
                ],
            ),
            ToolInputField(
                name="mp3_bitrate",
                label="MP3 Audio Bitrate",
                type="select",
                required=False,
                default="192k",
                visible_when={"output_format": "mp3"},
                options=[
                    SelectOption(label="128 kbps (Compact)", value="128k"),
                    SelectOption(label="192 kbps (Standard)", value="192k"),
                    SelectOption(label="256 kbps (High)", value="256k"),
                    SelectOption(label="320 kbps (Maximum)", value="320k"),
                ],
            ),
            ToolInputField(
                name="gif_fps",
                label="GIF Frame Rate (FPS)",
                type="integer",
                required=False,
                default=12,
                min_value=5,
                max_value=30,
                visible_when={"output_format": "gif"},
            ),
            ToolInputField(
                name="gif_width",
                label="GIF Width (px)",
                type="integer",
                required=False,
                default=480,
                min_value=160,
                max_value=1280,
                visible_when={"output_format": "gif"},
            ),
            ToolInputField(
                name="start_seconds",
                label="Trim Start (seconds, Optional)",
                type="text",
                required=False,
                placeholder="e.g. 5 or 00:00:10 (blank = beginning)",
            ),
            ToolInputField(
                name="duration_seconds",
                label="Trim Duration (seconds, Optional)",
                type="text",
                required=False,
                placeholder="e.g. 10 (blank = full video)",
            ),
            ToolInputField(
                name="output_path",
                label="Output File Path (Optional)",
                type="save_file",
                required=False,
                accept=["mp3", "gif"],
                placeholder="Defaults to <name>_converted.mp3 or .gif beside the video",
            ),
        ],
        preview_output=preview_video_to_media,
        runner=run_video_to_media,
    )
)
