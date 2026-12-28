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
from ._common import clean_path, collect_files, format_size


VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".m4v"}
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")


def _hms_to_sec(h: str, m: str, s: str) -> float:
    return int(h) * 3600.0 + int(m) * 60.0 + float(s)


def _probe_duration(ffmpeg_exe: str, video_path: Path) -> float:
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        [ffmpeg_exe, "-hide_banner", "-i", str(video_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creation_flags,
    )
    m = _DURATION_RE.search(proc.stderr or "")
    return _hms_to_sec(*m.groups()) if m else 0.0


def _run_ffmpeg_stream(
    cmd: list[str],
    total_duration: float,
    ctx: JobContext,
    pct_start: float = 5.0,
    pct_end: float = 95.0,
    label: str = "Processing",
) -> None:
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    tail: list[str] = []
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
    dur = total_duration
    for raw in proc.stderr:
        line = raw.strip()
        if not line:
            continue
        tail.append(line)
        if len(tail) > 20:
            tail.pop(0)
        if dur <= 0:
            dm = _DURATION_RE.search(line)
            if dm:
                dur = _hms_to_sec(*dm.groups())
        tm = _TIME_RE.search(line)
        if tm and dur > 0:
            cur = _hms_to_sec(*tm.groups())
            frac = min(1.0, max(0.0, cur / dur))
            pct = pct_start + frac * (pct_end - pct_start)
            ctx.progress(int(cur), int(dur), f"{label}: {cur:.1f}s / {dur:.1f}s", percent=pct)

    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"FFmpeg failed ({rc}): {' | '.join(tail[-4:])}")


def _resolve_output(mode: str, first_path: Path, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix else out.with_suffix(".mp4")
    if mode == "trim":
        return first_path.with_name(f"{first_path.stem}_trimmed{first_path.suffix}")
    if mode == "merge":
        return first_path.parent / "merged_video.mp4"
    return first_path.with_name(f"{first_path.stem}_compressed.mp4")


def preview_video_toolkit(params: dict[str, Any]) -> PreviewResult:
    mode = str(params.get("mode") or "compress")
    overwrite = bool(params.get("overwrite", False))
    errors: list[str] = []
    warnings: list[str] = []

    if not get_binary_path("ffmpeg"):
        errors.append("FFmpeg plugin is not installed. Use the Install FFmpeg button above.")

    if mode == "merge":
        raw_inputs = params.get("merge_inputs") or []
        files, w, e = collect_files(raw_inputs, allowed_exts=VIDEO_EXTS, natural_sort=True)
        warnings.extend(w)
        errors.extend(e)
        if len(files) < 2:
            errors.append("Add at least 2 video files to merge.")
        if not files:
            return PreviewResult(valid=False, errors=errors)
        output = _resolve_output(mode, files[0], params.get("output_path"))
        resolved = [str(f) for f in files]
    else:
        raw_video = clean_path(params.get("video_path"))
        if not raw_video:
            return PreviewResult(valid=False, errors=["Select a source video file."] + errors)
        src = Path(raw_video)
        if not src.is_file() or src.suffix.lower() not in VIDEO_EXTS:
            return PreviewResult(valid=False, errors=["Please select a valid video file."] + errors)
        output = _resolve_output(mode, src, params.get("output_path"))
        resolved = [str(src)]

    if str(output.resolve(strict=False)) in {str(Path(p).resolve(strict=False)) for p in resolved}:
        errors.append("Output path cannot overwrite an input video file.")

    exists = output.exists()
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    preset = str(params.get("size_preset_mb") or "25")
    desc = (
        f"losslessly trim {Path(resolved[0]).name} (-c copy)"
        if mode == "trim"
        else f"merge {len(resolved)} videos"
        if mode == "merge"
        else f"2-pass compress {Path(resolved[0]).name} to ~{preset} MB"
    )
    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=resolved,
        warnings=warnings,
        errors=errors,
        summary=f"Will {desc} -> {output.name}" if valid else None,
    )


def run_video_toolkit(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_video_toolkit(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Video Toolkit settings.")

    ffmpeg_exe = get_binary_path("ffmpeg")
    if not ffmpeg_exe:
        raise RuntimeError("FFmpeg is not installed.")

    mode = str(params.get("mode") or "compress")
    output = Path(preview.output_paths[0])
    overwrite = bool(params.get("overwrite", False))
    if output.exists() and not overwrite:
        raise FileExistsError(f"Output already exists and overwrite is disabled: {output}")

    output.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".pyhacks_vid_", suffix=output.suffix, dir=str(output.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        if mode == "trim":
            src = Path(preview.resolved_inputs[0])
            start_t = str(params.get("start_time") or "00:00:00").strip()
            end_t = str(params.get("end_time") or "").strip()
            cmd = [ffmpeg_exe, "-y", "-hide_banner", "-ss", start_t, "-i", str(src)]
            if end_t:
                cmd.extend(["-to", end_t])
            cmd.extend(["-c", "copy", "-avoid_negative_ts", "make_zero", str(tmp_path)])
            ctx.log(f"Lossless stream-copy trim ({start_t} -> {end_t or 'end'})...")
            _run_ffmpeg_stream(cmd, 0.0, ctx, 10.0, 95.0, label="Trimming")
        elif mode == "merge":
            files = [Path(p) for p in preview.resolved_inputs]
            with tempfile.TemporaryDirectory(prefix="pyhacks_concat_") as cdir:
                list_file = Path(cdir) / "concat_list.txt"
                lines = [
                    "file '" + str(f.resolve()).replace("'", "'\\''") + "'"
                    for f in files
                ]
                list_file.write_text("\n".join(lines), encoding="utf-8")
                ctx.log(f"Merging {len(files)} video files via FFmpeg concat...")
                cmd_copy = [
                    ffmpeg_exe, "-y", "-hide_banner",
                    "-f", "concat", "-safe", "0", "-i", str(list_file),
                    "-c", "copy", str(tmp_path),
                ]
                try:
                    _run_ffmpeg_stream(cmd_copy, 0.0, ctx, 10.0, 92.0, label="Merging (stream copy)")
                except RuntimeError:
                    ctx.log("Stream-copy concat failed (mismatched codecs); re-encoding cleanly...", level="warning")
                    cmd_re = [
                        ffmpeg_exe, "-y", "-hide_banner",
                        "-f", "concat", "-safe", "0", "-i", str(list_file),
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                        "-c:a", "aac", "-b:a", "128k", str(tmp_path),
                    ]
                    _run_ffmpeg_stream(cmd_re, 0.0, ctx, 20.0, 95.0, label="Merging (re-encode)")
        else:
            # Two-pass bitrate compression targeting MB ceiling
            src = Path(preview.resolved_inputs[0])
            preset_val = str(params.get("size_preset_mb") or "25")
            target_mb = float(params.get("custom_target_mb") or 25) if preset_val == "custom" else float(preset_val)
            duration = _probe_duration(ffmpeg_exe, src)
            if duration <= 0.5:
                raise RuntimeError("Could not detect video duration for 2-pass target-size compression.")

            audio_kbps = 96.0 if target_mb <= 16 else 128.0
            total_kbits = target_mb * 8192.0 * 0.94  # 6% container overhead safety margin
            video_kbps = max(120.0, (total_kbits / duration) - audio_kbps)
            ctx.log(
                f"2-pass compressing {src.name} ({duration:.1f}s) to ~{target_mb:.1f} MB "
                f"(video={video_kbps:.0f}k, audio={audio_kbps:.0f}k)..."
            )

            with tempfile.TemporaryDirectory(prefix="pyhacks_2pass_") as pdir:
                passlog = str(Path(pdir) / "ffmpeg2pass")
                null_sink = "NUL" if os.name == "nt" else "/dev/null"
                cmd_p1 = [
                    ffmpeg_exe, "-y", "-hide_banner", "-i", str(src),
                    "-c:v", "libx264", "-b:v", f"{int(video_kbps)}k",
                    "-pass", "1", "-passlogfile", passlog,
                    "-an", "-f", "mp4", null_sink,
                ]
                _run_ffmpeg_stream(cmd_p1, duration, ctx, 5.0, 48.0, label="Pass 1/2")

                cmd_p2 = [
                    ffmpeg_exe, "-y", "-hide_banner", "-i", str(src),
                    "-c:v", "libx264", "-b:v", f"{int(video_kbps)}k",
                    "-pass", "2", "-passlogfile", passlog,
                    "-c:a", "aac", "-b:a", f"{int(audio_kbps)}k",
                    "-movflags", "+faststart", str(tmp_path),
                ]
                _run_ffmpeg_stream(cmd_p2, duration, ctx, 50.0, 96.0, label="Pass 2/2")

        os.replace(tmp_path, output)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    after_bytes = output.stat().st_size
    summary = f"Video {mode} finished ({format_size(after_bytes)}) -> {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"mode": mode, "output_size_bytes": after_bytes},
    )


registry.register(
    ToolSpec(
        id="video_toolkit",
        title="Compress, Trim & Merge Video",
        section="image_media",
        description="Lossless stream-copy trim (-c copy), concat merge, and 2-pass target-size video compression (16/25/50 MB presets) using on-demand FFmpeg.",
        icon="Clapperboard",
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
                name="mode",
                label="Video Operation",
                type="select",
                required=True,
                default="compress",
                options=[
                    SelectOption(label="Compress to Target Size (2-Pass Presets)", value="compress"),
                    SelectOption(label="Lossless Trim (-c copy)", value="trim"),
                    SelectOption(label="Merge Multiple Videos (Concat)", value="merge"),
                ],
            ),
            ToolInputField(
                name="video_path",
                label="Source Video File",
                type="file",
                required=True,
                accept=["mp4", "mkv", "avi", "mov", "webm", "m4v"],
                visible_when={"mode": ["compress", "trim"]},
            ),
            ToolInputField(
                name="merge_inputs",
                label="Videos to Merge (In Order)",
                type="files",
                required=True,
                accept=["mp4", "mkv", "avi", "mov", "webm", "m4v"],
                visible_when={"mode": "merge"},
            ),
            ToolInputField(
                name="size_preset_mb",
                label="Target Size Preset",
                type="select",
                required=False,
                default="25",
                visible_when={"mode": "compress"},
                options=[
                    SelectOption(label="8 MB (Discord Free)", value="8"),
                    SelectOption(label="16 MB (WhatsApp / Messaging)", value="16"),
                    SelectOption(label="25 MB (Gmail / Email Attachment)", value="25"),
                    SelectOption(label="50 MB (Shareable HD)", value="50"),
                    SelectOption(label="Custom MB Ceiling", value="custom"),
                ],
            ),
            ToolInputField(
                name="custom_target_mb",
                label="Custom Target Size (MB)",
                type="number",
                required=False,
                default=20,
                min_value=1,
                max_value=4000,
                visible_when={"mode": "compress", "size_preset_mb": "custom"},
            ),
            ToolInputField(
                name="start_time",
                label="Trim Start (HH:MM:SS or seconds)",
                type="text",
                required=False,
                default="00:00:00",
                placeholder="e.g. 00:00:10 or 10",
                visible_when={"mode": "trim"},
            ),
            ToolInputField(
                name="end_time",
                label="Trim End (HH:MM:SS or seconds, Optional)",
                type="text",
                required=False,
                placeholder="e.g. 00:01:30 (blank = end of video)",
                visible_when={"mode": "trim"},
            ),
            ToolInputField(
                name="output_path",
                label="Output Video Path (Optional)",
                type="save_file",
                required=False,
                accept=["mp4", "mkv", "mov"],
                placeholder="Defaults beside the source video",
            ),
        ],
        preview_output=preview_video_toolkit,
        runner=run_video_toolkit,
    )
)
