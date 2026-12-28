from __future__ import annotations

import base64
import io
import os
import signal
import sys
import threading
from pathlib import Path
from typing import Any

import fitz
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from PIL import Image
from pypdf import PdfReader

from .core.plugins import (
    PLUGIN_DEFS,
    install_plugin,
    list_all_plugins,
    uninstall_plugin,
)
from .jobs import JobManager
from .models import (
    ImagePreviewResponse,
    InspectImageRequest,
    InspectPdfRequest,
    JobSnapshot,
    PdfFormFieldInfo,
    PdfFormsResponse,
    PdfInfo,
    PdfPageThumbnail,
    PdfThumbnailsResponse,
    PluginStatus,
    PreviewResult,
    ScreenCaptureRequest,
    ScreenCaptureResponse,
    SectionSpec,
    ToolMetadata,
    ToolParamsRequest,
)
from .registry import registry
from .tools._common import open_image_any
from .tools.id_card_scanner import detect_card_corners_norm
from .tools.screen_region_ocr import capture_screen_png

# Register all built-in tools on import.
from . import tools as _tools  # noqa: F401

APP_VERSION = "0.6.0"

app = FastAPI(title="PyHacks Desktop Suite Backend", version=APP_VERSION)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:1420",
        "http://127.0.0.1:1420",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://tauri.localhost",
        "https://tauri.localhost",
        "tauri://localhost",
    ],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

job_manager = JobManager()


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": APP_VERSION,
        "python": sys.version.split()[0],
        "tools_count": len(registry.list_tools()),
    }


@app.get("/api/sections", response_model=list[SectionSpec])
def list_sections() -> list[SectionSpec]:
    return registry.list_sections()


@app.get("/api/tools", response_model=list[ToolMetadata])
def list_tools() -> list[ToolMetadata]:
    return registry.list_tools()


@app.get("/api/tools/{tool_id}", response_model=ToolMetadata)
def get_tool(tool_id: str) -> ToolMetadata:
    spec = registry.get(tool_id)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Unknown tool: {tool_id}")
    return spec.to_metadata()


@app.post("/api/inspect/pdf", response_model=PdfInfo)
def inspect_pdf(request: InspectPdfRequest) -> PdfInfo:
    cleaned = request.path.strip().strip("\"'")
    pdf_path = Path(cleaned)
    if not pdf_path.is_file():
        return PdfInfo(path=cleaned, filename=pdf_path.name or cleaned, error="File not found.")

    size = pdf_path.stat().st_size
    if pdf_path.suffix.lower() != ".pdf":
        return PdfInfo(path=str(pdf_path), filename=pdf_path.name, file_size_bytes=size, error="Not a .pdf file.")

    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return PdfInfo(
                path=str(pdf_path),
                filename=pdf_path.name,
                is_encrypted=True,
                file_size_bytes=size,
                error="This PDF is encrypted. Decrypt it with permission first.",
            )
        outline_count = 0
        try:
            with fitz.open(str(pdf_path)) as doc:
                outline_count = sum(1 for item in doc.get_toc(simple=True) if item[0] == 1)
        except Exception:  # noqa: BLE001
            outline_count = 0
        return PdfInfo(
            path=str(pdf_path),
            filename=pdf_path.name,
            page_count=len(reader.pages),
            is_encrypted=False,
            file_size_bytes=size,
            outline_count=outline_count,
        )
    except Exception as exc:  # noqa: BLE001
        return PdfInfo(path=str(pdf_path), filename=pdf_path.name, file_size_bytes=size, error=f"Could not read PDF: {exc}")


@app.post("/api/inspect/pdf/thumbnails", response_model=PdfThumbnailsResponse)
def inspect_pdf_thumbnails(request: InspectPdfRequest) -> PdfThumbnailsResponse:
    cleaned = request.path.strip().strip("\"'")
    pdf_path = Path(cleaned)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PdfThumbnailsResponse(path=cleaned, page_count=0, error="Valid .pdf file not found.")

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PdfThumbnailsResponse(
                    path=str(pdf_path),
                    page_count=0,
                    error="PDF is encrypted. Unlock it first to preview thumbnails.",
                )
            total = len(doc)
            thumbs: list[PdfPageThumbnail] = []

            if request.page is not None:
                page_indices = [request.page - 1] if 1 <= request.page <= total else []
                truncated = False
            else:
                limit = max(1, min(60, request.max_pages))
                page_indices = list(range(min(total, limit)))
                truncated = total > limit

            for idx in page_indices:
                page = doc[idx]
                rect = page.rect
                scale = request.thumb_width / max(rect.width, 1.0)
                scale = max(0.1, min(2.0, scale))
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                jpg_bytes = pix.tobytes("jpeg", jpg_quality=78)
                b64 = base64.b64encode(jpg_bytes).decode("ascii")
                thumbs.append(
                    PdfPageThumbnail(
                        page=idx + 1,
                        width=pix.width,
                        height=pix.height,
                        rotation=page.rotation,
                        data_url=f"data:image/jpeg;base64,{b64}",
                    )
                )
            return PdfThumbnailsResponse(
                path=str(pdf_path),
                page_count=total,
                thumbnails=thumbs,
                truncated=truncated,
            )
    except Exception as exc:  # noqa: BLE001
        return PdfThumbnailsResponse(path=str(pdf_path), page_count=0, error=f"Could not render thumbnails: {exc}")


@app.post("/api/inspect/pdf/forms", response_model=PdfFormsResponse)
def inspect_pdf_forms(request: InspectPdfRequest) -> PdfFormsResponse:
    cleaned = request.path.strip().strip("\"'")
    pdf_path = Path(cleaned)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PdfFormsResponse(path=cleaned, error="Valid .pdf file not found.")

    try:
        with fitz.open(str(pdf_path)) as doc:
            if doc.is_encrypted:
                return PdfFormsResponse(path=str(pdf_path), error="PDF is encrypted.")
            fields: list[PdfFormFieldInfo] = []
            seen: set[str] = set()
            for page_idx, page in enumerate(doc, start=1):
                for widget in page.widgets() or []:
                    fname = widget.field_name or f"field_{page_idx}_{len(fields)}"
                    if fname in seen:
                        continue
                    seen.add(fname)
                    if widget.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                        ftype = "checkbox"
                        val: Any = bool(widget.field_value)
                    elif widget.field_type in (
                        fitz.PDF_WIDGET_TYPE_COMBOBOX,
                        fitz.PDF_WIDGET_TYPE_LISTBOX,
                    ):
                        ftype = "choice"
                        val = str(widget.field_value or "")
                    else:
                        ftype = "text"
                        val = str(widget.field_value or "")
                    opts = [str(o) for o in (widget.choice_values or [])]
                    fields.append(
                        PdfFormFieldInfo(
                            name=fname,
                            label=widget.field_label or fname,
                            field_type=ftype,
                            value=val,
                            page=page_idx,
                            options=opts,
                        )
                    )
            return PdfFormsResponse(path=str(pdf_path), page_count=len(doc), fields=fields)
    except Exception as exc:  # noqa: BLE001
        return PdfFormsResponse(path=str(pdf_path), error=f"Could not read form fields: {exc}")


@app.post("/api/inspect/image", response_model=ImagePreviewResponse)
def inspect_image(request: InspectImageRequest) -> ImagePreviewResponse:
    cleaned = request.path.strip().strip("\"'")
    img_path = Path(cleaned)
    if not img_path.is_file():
        return ImagePreviewResponse(path=cleaned, error="Image file not found.")

    try:
        img = open_image_any(img_path).convert("RGB")
        orig_w, orig_h = img.size
        corners = detect_card_corners_norm(img) if request.detect_card else None

        preview = img.copy()
        preview.thumbnail((request.max_dim, request.max_dim), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        preview.save(buf, format="JPEG", quality=82)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return ImagePreviewResponse(
            path=str(img_path),
            width=orig_w,
            height=orig_h,
            data_url=f"data:image/jpeg;base64,{b64}",
            detected_corners=corners,
        )
    except Exception as exc:  # noqa: BLE001
        return ImagePreviewResponse(path=str(img_path), error=f"Could not load image: {exc}")


@app.post("/api/screen/capture", response_model=ScreenCaptureResponse)
def capture_screen(request: ScreenCaptureRequest) -> ScreenCaptureResponse:
    try:
        cid, w, h, data_url = capture_screen_png(
            delay_seconds=request.delay_seconds,
            monitor_index=request.monitor_index,
        )
        return ScreenCaptureResponse(width=w, height=h, data_url=data_url, capture_id=cid)
    except Exception as exc:  # noqa: BLE001
        return ScreenCaptureResponse(width=0, height=0, data_url="", capture_id="", error=str(exc))


@app.post("/api/tools/{tool_id}/preview", response_model=PreviewResult)
def preview_tool(tool_id: str, request: ToolParamsRequest) -> PreviewResult:
    spec = registry.get(tool_id)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Unknown tool: {tool_id}")
    return spec.preview_output(request.params)


@app.post("/api/tools/{tool_id}/run")
def run_tool(tool_id: str, request: ToolParamsRequest) -> dict[str, str]:
    spec = registry.get(tool_id)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Unknown tool: {tool_id}")
    job_id = job_manager.start_job(tool_id, request.params, spec.runner)
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}", response_model=JobSnapshot)
def get_job(job_id: str) -> JobSnapshot:
    snapshot = job_manager.get_snapshot(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    return snapshot


@app.get("/api/jobs/{job_id}/events")
async def stream_job_events(job_id: str) -> StreamingResponse:
    return StreamingResponse(
        job_manager.subscribe_sse(job_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/plugins", response_model=list[PluginStatus])
def get_plugins() -> list[PluginStatus]:
    return list_all_plugins()


@app.post("/api/plugins/{plugin_id}/install")
def start_plugin_install(
    plugin_id: str,
    model_size: str | None = Query(default=None),
) -> dict[str, str]:
    if plugin_id not in PLUGIN_DEFS:
        raise HTTPException(status_code=404, detail=f"Unknown plugin: {plugin_id}")
    job_id = job_manager.start_job(
        f"plugin_install:{plugin_id}",
        {"plugin_id": plugin_id, "model_size": model_size},
        lambda _params, ctx: install_plugin(plugin_id, ctx, model_size=model_size),
    )
    return {"job_id": job_id}


@app.delete("/api/plugins/{plugin_id}", response_model=PluginStatus)
def remove_plugin(plugin_id: str) -> PluginStatus:
    if plugin_id not in PLUGIN_DEFS:
        raise HTTPException(status_code=404, detail=f"Unknown plugin: {plugin_id}")
    return uninstall_plugin(plugin_id)


@app.post("/api/shutdown")
def shutdown() -> dict[str, str]:
    def _terminate() -> None:
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Timer(0.1, _terminate).start()
    return {"status": "shutting_down"}
