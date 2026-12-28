from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.plugins import get_whisper_models_dir, resolve_plugin_status
from ..jobs import JobContext
from ..models import ExternalDependency, PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


MEDIA_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".wma", ".mp4", ".mkv", ".avi", ".mov", ".webm"}


def _format_srt_timestamp(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hrs = ms_total // 3_600_000
    mins = (ms_total % 3_600_000) // 60_000
    secs = (ms_total % 60_000) // 1000
    ms = ms_total % 1000
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def preview_offline_transcriber(params: dict[str, Any]) -> PreviewResult:
    raw_media = clean_path(params.get("media_path"))
    model_size = str(params.get("model_size") or "small")
    overwrite = bool(params.get("overwrite", False))

    errors: list[str] = []
    status = resolve_plugin_status("whisper_models")
    if not status.installed:
        errors.append("Whisper model is not downloaded yet. Click Install Whisper Model above.")

    if not raw_media:
        return PreviewResult(valid=False, errors=["Select an audio or video file to transcribe."] + errors)

    src = Path(raw_media)
    if not src.is_file() or src.suffix.lower() not in MEDIA_EXTS:
        return PreviewResult(valid=False, errors=["Please select a valid audio or video file."] + errors)

    out_dir = Path(clean_path(params.get("output_dir"))) if clean_path(params.get("output_dir")) else src.parent
    txt_out = out_dir / f"{src.stem}_transcript.txt"
    srt_out = out_dir / f"{src.stem}_subtitles.srt"

    existing = [str(p) for p in (txt_out, srt_out) if p.exists()]
    warnings: list[str] = []
    if existing and not overwrite:
        warnings.append("Transcript or subtitle file already exists. Confirm overwrite or pick another output folder.")

    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(txt_out), str(srt_out)],
        output_exists=len(existing) > 0,
        existing_paths=existing,
        resolved_inputs=[str(src)],
        warnings=warnings,
        errors=errors,
        summary=(
            f"Will transcribe {src.name} with faster-whisper ({model_size}, int8 CPU, beam_size=5) -> .txt & .srt"
            if valid
            else None
        ),
    )


def run_offline_transcriber(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_offline_transcriber(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid Transcription settings.")

    from faster_whisper import WhisperModel
    from faster_whisper.utils import download_model

    src = Path(preview.resolved_inputs[0])
    txt_out = Path(preview.output_paths[0])
    srt_out = Path(preview.output_paths[1])
    model_size = str(params.get("model_size") or "small")
    lang_choice = str(params.get("language") or "auto")
    language = None if lang_choice == "auto" else lang_choice
    overwrite = bool(params.get("overwrite", False))

    model_dir = get_whisper_models_dir() / model_size
    if not any(model_dir.rglob("model.bin")) if model_dir.exists() else True:
        ctx.log(f"Downloading Whisper '{model_size}' CTranslate2 model into {model_dir}...")
        ctx.progress(5, 100, f"Downloading Whisper '{model_size}'...", percent=5.0)
        model_dir.mkdir(parents=True, exist_ok=True)
        download_model(model_size, output_dir=str(model_dir))

    ctx.log(f"Loading faster-whisper '{model_size}' (CPU int8 quantization)...")
    ctx.progress(12, 100, "Loading Whisper model into memory...", percent=12.0)

    model = WhisperModel(str(model_dir), device="cpu", compute_type="int8")

    # Keep beam_size=5 and default temperature fallback tuple to prevent Arabic repetition loops
    segments_iter, info = model.transcribe(
        str(src),
        language=language,
        beam_size=5,
        temperature=(0.0, 0.2, 0.4, 0.6, 0.8, 1.0),
        vad_filter=True,
    )

    total_dur = float(getattr(info, "duration", 0.0) or 0.0)
    detected_lang = getattr(info, "language", language or "unknown")
    ctx.log(
        f"Detected language: {detected_lang} (duration: {total_dur:.1f}s). Streaming segments..."
    )

    txt_lines: list[str] = []
    srt_blocks: list[str] = []
    seg_count = 0

    for seg in segments_iter:
        seg_count += 1
        clean_text = seg.text.strip()
        txt_lines.append(clean_text)
        start_s = _format_srt_timestamp(seg.start)
        end_s = _format_srt_timestamp(seg.end)
        srt_blocks.append(f"{seg_count}\n{start_s} --> {end_s}\n{clean_text}\n")
        ctx.log(f"[{start_s[:8]} -> {end_s[:8]}] {clean_text}")

        if total_dur > 0:
            pct = min(95.0, 15.0 + (seg.end / total_dur) * 80.0)
            ctx.progress(
                int(seg.end),
                int(total_dur),
                f"Transcribed {seg.end:.1f}s / {total_dur:.1f}s ({seg_count} segments)",
                percent=pct,
            )

    atomic_write_file(
        txt_out,
        lambda tmp: tmp.write_text("\n".join(txt_lines), encoding="utf-8-sig"),
        overwrite=overwrite,
    )
    atomic_write_file(
        srt_out,
        lambda tmp: tmp.write_text("\n".join(srt_blocks), encoding="utf-8-sig"),
        overwrite=overwrite,
    )

    summary = f"Transcribed {seg_count} segments ({detected_lang}) -> {txt_out.name} & {srt_out.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(txt_out), str(srt_out)],
        summary=summary,
        metrics={
            "segments": seg_count,
            "detected_language": detected_lang,
            "duration_seconds": round(total_dur, 1),
        },
    )


registry.register(
    ToolSpec(
        id="offline_transcriber",
        title="Offline Transcription (Audio/Video -> TXT/SRT)",
        section="converters",
        description="Transcribe Arabic & English audio/video offline to .txt and .srt subtitles using faster-whisper (int8 CPU, beam_size=5, live SSE segments).",
        icon="Mic",
        dependencies=[
            ExternalDependency(
                id="whisper_models",
                name="Offline Whisper Model (faster-whisper)",
                binary="whisper",
                required=True,
                approx_size_mb=465,
            )
        ],
        inputs=[
            ToolInputField(
                name="media_path",
                label="Audio or Video File",
                type="file",
                required=True,
                accept=["mp3", "wav", "m4a", "ogg", "flac", "mp4", "mkv", "mov", "webm"],
            ),
            ToolInputField(
                name="model_size",
                label="Whisper Model Size",
                type="select",
                required=True,
                default="small",
                options=[
                    SelectOption(label="small (~465 MB — Fast & Accurate)", value="small"),
                    SelectOption(label="medium (~1.5 GB — High Arabic/English Accuracy)", value="medium"),
                    SelectOption(label="large-v3-turbo (~1.6 GB — Best Quality)", value="large-v3-turbo"),
                ],
            ),
            ToolInputField(
                name="language",
                label="Spoken Language",
                type="select",
                required=True,
                default="auto",
                options=[
                    SelectOption(label="Auto-Detect Language", value="auto"),
                    SelectOption(label="Arabic (ar)", value="ar"),
                    SelectOption(label="English (en)", value="en"),
                ],
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults beside the source audio/video file",
            ),
        ],
        preview_output=preview_offline_transcriber,
        runner=run_offline_transcriber,
    )
)
