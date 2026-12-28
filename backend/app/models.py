from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


InputFieldType = Literal[
    "file",
    "files",
    "folder",
    "files_or_folders",
    "save_file",
    "integer",
    "number",
    "text",
    "textarea",
    "password",
    "boolean",
    "select",
    "color",
]

ToolUiMode = Literal[
    "standard",
    "page_editor",
    "page_reorder",
    "pdf_annotator",
    "pdf_form_sign",
    "pdf_redactor",
    "pdf_compare",
    "id_scanner",
    "image_redactor",
    "disk_analyzer",
    "dry_run_table",
    "duplicate_finder",
    "qr_generator",
    "screen_ocr",
]

LogLevel = Literal["info", "success", "warning", "error"]
JobStatus = Literal["pending", "running", "succeeded", "failed"]


class SelectOption(BaseModel):
    label: str
    value: str


class ToolInputField(BaseModel):
    name: str
    label: str
    type: InputFieldType
    required: bool = True
    description: Optional[str] = None
    placeholder: Optional[str] = None
    default: Any = None
    accept: Optional[list[str]] = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    options: Optional[list[SelectOption]] = None
    inspector: Optional[str] = None
    save_default_ext: Optional[str] = None
    visible_when: Optional[dict[str, Any]] = None


class ExternalDependency(BaseModel):
    id: str
    name: str
    binary: str
    required: bool = True
    installed: bool = False
    source: Optional[str] = None
    resolved_path: Optional[str] = None
    approx_size_mb: int = 50
    install_hint: Optional[str] = None
    can_auto_install: bool = True


class PluginStatus(BaseModel):
    id: str
    name: str
    description: str
    binary: str
    installed: bool
    source: Optional[str] = None
    resolved_path: Optional[str] = None
    managed_dir: str
    disk_usage_bytes: int = 0
    approx_size_mb: int = 50
    can_auto_install: bool = True
    can_uninstall: bool = False
    used_by: list[str] = Field(default_factory=list)
    notes: Optional[str] = None
    category: Literal["binary", "model"] = "binary"


class PlannedToolSummary(BaseModel):
    title: str
    description: str
    phase: int


class SectionSpec(BaseModel):
    id: str
    title: str
    description: str
    icon: str
    planned_tools: list[PlannedToolSummary] = Field(default_factory=list)


class ToolMetadata(BaseModel):
    id: str
    title: str
    section: str
    description: str
    icon: str
    inputs: list[ToolInputField]
    dependencies: list[ExternalDependency] = Field(default_factory=list)
    supports_overwrite_prompt: bool = True
    requires_preview_confirmation: bool = False
    ui_mode: ToolUiMode = "standard"
    non_destructive_note: str = "Original input files are never modified."


class PreviewResult(BaseModel):
    valid: bool
    output_paths: list[str] = Field(default_factory=list)
    output_exists: bool = False
    existing_paths: list[str] = Field(default_factory=list)
    resolved_inputs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    summary: Optional[str] = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    output_paths: list[str] = Field(default_factory=list)
    summary: str
    metrics: dict[str, Any] = Field(default_factory=dict)


class PdfInfo(BaseModel):
    path: str
    filename: str
    page_count: Optional[int] = None
    is_encrypted: bool = False
    file_size_bytes: int = 0
    outline_count: int = 0
    error: Optional[str] = None


class PdfPageThumbnail(BaseModel):
    page: int
    width: int
    height: int
    rotation: int
    data_url: str


class PdfThumbnailsResponse(BaseModel):
    path: str
    page_count: int
    thumbnails: list[PdfPageThumbnail] = Field(default_factory=list)
    truncated: bool = False
    error: Optional[str] = None


class PdfFormFieldInfo(BaseModel):
    name: str
    label: str
    field_type: str  # "text" | "checkbox" | "choice" | "other"
    value: Any = ""
    page: int = 1
    options: list[str] = Field(default_factory=list)


class PdfFormsResponse(BaseModel):
    path: str
    page_count: int = 0
    fields: list[PdfFormFieldInfo] = Field(default_factory=list)
    error: Optional[str] = None


class ImagePreviewResponse(BaseModel):
    path: str
    width: int = 0
    height: int = 0
    data_url: str = ""
    detected_corners: Optional[list[list[float]]] = None
    error: Optional[str] = None


class ScreenCaptureResponse(BaseModel):
    width: int
    height: int
    data_url: str
    capture_id: str
    error: Optional[str] = None


class JobLogEntry(BaseModel):
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    level: LogLevel = "info"
    message: str


class JobProgress(BaseModel):
    current: int = 0
    total: int = 100
    percent: float = 0.0
    message: str = ""


class JobSnapshot(BaseModel):
    job_id: str
    tool_id: str
    status: JobStatus
    progress: JobProgress = Field(default_factory=JobProgress)
    logs: list[JobLogEntry] = Field(default_factory=list)
    result: Optional[ToolResult] = None
    error: Optional[str] = None
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    finished_at: Optional[str] = None


class ToolParamsRequest(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)


class InspectPdfRequest(BaseModel):
    path: str
    max_pages: int = 40
    thumb_width: int = 180
    page: Optional[int] = None


class InspectImageRequest(BaseModel):
    path: str
    max_dim: int = 1200
    detect_card: bool = False


class ScreenCaptureRequest(BaseModel):
    delay_seconds: float = 0.0
    monitor_index: int = 1
