export type InputFieldType =
  | "file"
  | "files"
  | "folder"
  | "files_or_folders"
  | "save_file"
  | "integer"
  | "number"
  | "text"
  | "textarea"
  | "password"
  | "boolean"
  | "select"
  | "color";

export type ToolUiMode =
  | "standard"
  | "page_editor"
  | "page_reorder"
  | "pdf_annotator"
  | "pdf_form_sign"
  | "pdf_redactor"
  | "pdf_compare"
  | "id_scanner"
  | "image_redactor"
  | "disk_analyzer"
  | "dry_run_table"
  | "duplicate_finder"
  | "qr_generator"
  | "screen_ocr";

export type LogLevel = "info" | "success" | "warning" | "error";
export type JobStatus = "pending" | "running" | "succeeded" | "failed";

export interface SelectOption {
  label: string;
  value: string;
}

export interface ToolInputField {
  name: string;
  label: string;
  type: InputFieldType;
  required: boolean;
  description?: string | null;
  placeholder?: string | null;
  default?: unknown;
  accept?: string[] | null;
  min_value?: number | null;
  max_value?: number | null;
  options?: SelectOption[] | null;
  inspector?: string | null;
  save_default_ext?: string | null;
  visible_when?: Record<string, unknown> | null;
}

export interface ExternalDependency {
  id: string;
  name: string;
  binary: string;
  required: boolean;
  installed: boolean;
  source?: string | null;
  resolved_path?: string | null;
  approx_size_mb: number;
  install_hint?: string | null;
  can_auto_install: boolean;
}

export interface PluginStatus {
  id: string;
  name: string;
  description: string;
  binary: string;
  installed: boolean;
  source?: string | null;
  resolved_path?: string | null;
  managed_dir: string;
  disk_usage_bytes: number;
  approx_size_mb: number;
  can_auto_install: boolean;
  can_uninstall: boolean;
  used_by: string[];
  notes?: string | null;
  category?: "binary" | "model";
}

export interface PlannedToolSummary {
  title: string;
  description: string;
  phase: number;
}

export interface SectionSpec {
  id: string;
  title: string;
  description: string;
  icon: string;
  planned_tools: PlannedToolSummary[];
}

export interface ToolMetadata {
  id: string;
  title: string;
  section: string;
  description: string;
  icon: string;
  inputs: ToolInputField[];
  dependencies: ExternalDependency[];
  supports_overwrite_prompt: boolean;
  requires_preview_confirmation: boolean;
  ui_mode: ToolUiMode;
  non_destructive_note: string;
}

export interface PreviewResult {
  valid: boolean;
  output_paths: string[];
  output_exists: boolean;
  existing_paths: string[];
  resolved_inputs: string[];
  warnings: string[];
  errors: string[];
  summary?: string | null;
  extra: Record<string, unknown>;
}

export interface ToolResult {
  output_paths: string[];
  summary: string;
  metrics: Record<string, unknown>;
}

export interface PdfInfo {
  path: string;
  filename: string;
  page_count: number | null;
  is_encrypted: boolean;
  file_size_bytes: number;
  outline_count: number;
  error?: string | null;
}

export interface PdfPageThumbnail {
  page: number;
  width: number;
  height: number;
  rotation: number;
  data_url: string;
}

export interface PdfThumbnailsResponse {
  path: string;
  page_count: number;
  thumbnails: PdfPageThumbnail[];
  truncated: boolean;
  error?: string | null;
}

export interface PdfFormFieldInfo {
  name: string;
  label: string;
  field_type: "text" | "checkbox" | "choice" | "other";
  value: unknown;
  page: number;
  options: string[];
}

export interface PdfFormsResponse {
  path: string;
  page_count: number;
  fields: PdfFormFieldInfo[];
  error?: string | null;
}

export interface ImagePreviewResponse {
  path: string;
  width: number;
  height: number;
  data_url: string;
  detected_corners?: number[][] | null;
  error?: string | null;
}

export interface ScreenCaptureResponse {
  width: number;
  height: number;
  data_url: string;
  capture_id: string;
  error?: string | null;
}

export interface JobLogEntry {
  timestamp: string;
  level: LogLevel;
  message: string;
}

export interface JobProgress {
  current: number;
  total: number;
  percent: number;
  message: string;
}

export interface JobSnapshot {
  job_id: string;
  tool_id: string;
  status: JobStatus;
  progress: JobProgress;
  logs: JobLogEntry[];
  result?: ToolResult | null;
  error?: string | null;
  created_at: string;
  finished_at?: string | null;
}

export interface BackendInfo {
  status: "starting" | "ready" | "error" | "stopped";
  baseUrl: string | null;
  port: number | null;
  error: string | null;
  recentLogs: string[];
}

export interface HealthResponse {
  status: string;
  version: string;
  python: string;
  tools_count: number;
}
