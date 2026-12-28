import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  FolderOpen,
  Loader2,
  ShieldAlert,
  Star,
  Trash2,
  XCircle,
} from "lucide-react";
import { DynamicToolForm, isFieldVisible } from "@/components/DynamicToolForm";
import { DiskAnalyzerPanel } from "@/components/panels/DiskAnalyzerPanel";
import { DryRunPreviewPanel } from "@/components/panels/DryRunPreviewPanel";
import { DuplicateFinderPanel } from "@/components/panels/DuplicateFinderPanel";
import {
  IdCardScannerPanel,
  ImageBlurPixelatePanel,
  ScreenRegionOcrPanel,
  type ImageRegion,
} from "@/components/panels/ImageInteractivePanels";
import { MissingDependencyCard } from "@/components/panels/MissingDependencyCard";
import { PdfPageEditorPanel } from "@/components/panels/PdfPageEditorPanel";
import {
  PdfClickPlacementCard,
  PdfCompareResultPanel,
  PdfFormSignPanel,
  PdfPageReorderPanel,
  PdfVisualRedactorPanel,
  type RedactBox,
} from "@/components/panels/PdfVisualPanels";
import {
  QrLivePreviewCard,
  QrModeTabs,
} from "@/components/panels/QrPreviewPanel";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { useI18n } from "@/i18n";
import {
  inspectPdf,
  previewTool,
  runTool,
  subscribeJobEvents,
} from "@/lib/api";
import { loadToolPrefs, saveToolPrefs } from "@/lib/prefs";
import {
  openPathInOs,
  revealInExplorer,
  subscribeDragDrop,
} from "@/lib/tauri";
import { cn, formatBytes, formatLogTime, getBaseName } from "@/lib/utils";
import type {
  JobLogEntry,
  JobProgress,
  JobStatus,
  PdfInfo,
  PreviewResult,
  SectionSpec,
  ToolInputField,
  ToolMetadata,
  ToolResult,
} from "@/types/api";

const FILE_INPUT_TYPES: ToolInputField["type"][] = [
  "file",
  "files",
  "files_or_folders",
  "folder",
];

interface ToolWorkspaceProps {
  baseUrl: string;
  section: SectionSpec;
  tool: ToolMetadata;
  isFavorite: boolean;
  onToggleFavorite: (toolId: string) => void;
  onBack: () => void;
  onPluginsChanged: () => void;
}

function buildInitialValues(tool: ToolMetadata): Record<string, unknown> {
  const saved = loadToolPrefs(tool.id);
  const initial: Record<string, unknown> = {};
  for (const field of tool.inputs) {
    if (saved[field.name] !== undefined) {
      initial[field.name] = saved[field.name];
    } else if (field.default !== undefined && field.default !== null) {
      initial[field.name] = field.default;
    } else if (field.type === "files" || field.type === "files_or_folders") {
      initial[field.name] = [];
    } else if (field.type === "boolean") {
      initial[field.name] = false;
    } else {
      initial[field.name] = "";
    }
  }
  return initial;
}

export const ToolWorkspace: React.FC<ToolWorkspaceProps> = ({
  baseUrl,
  section,
  tool,
  isFavorite,
  onToggleFavorite,
  onBack,
  onPluginsChanged,
}) => {
  const { t, tSectionTitle, tToolTitle } = useI18n();

  const [values, setValues] = useState<Record<string, unknown>>(() =>
    buildInitialValues(tool)
  );
  const [overwriteConfirmed, setOverwriteConfirmed] = useState(false);
  const [dryRunConfirmed, setDryRunConfirmed] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  // Visual editor state (Phases 2-6)
  const [pageRotations, setPageRotations] = useState<Record<string, number>>(
    {}
  );
  const [deletedPages, setDeletedPages] = useState<number[]>([]);
  const [pageOrder, setPageOrder] = useState<number[]>([]);
  const [formValues, setFormValues] = useState<Record<string, unknown>>({});
  const [redactBoxes, setRedactBoxes] = useState<RedactBox[]>([]);
  const [frontCorners, setFrontCorners] = useState<number[][] | null>(null);
  const [backCorners, setBackCorners] = useState<number[][] | null>(null);
  const [imageRegions, setImageRegions] = useState<ImageRegion[]>([]);
  const [captureId, setCaptureId] = useState("");
  const [screenRegion, setScreenRegion] = useState<ImageRegion | null>(null);

  const [pdfInfoMap, setPdfInfoMap] = useState<Record<string, PdfInfo | null>>(
    {}
  );
  const [inspectingFields, setInspectingFields] = useState<
    Record<string, boolean>
  >({});
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewNonce, setPreviewNonce] = useState(0);
  const [showResolvedInputs, setShowResolvedInputs] = useState(false);
  const [isDragging, setIsDragging] = useState(false);

  // Job execution & collapsible log drawer state
  const [jobStatus, setJobStatus] = useState<JobStatus | "idle">("idle");
  const [progress, setProgress] = useState<JobProgress>({
    current: 0,
    total: 100,
    percent: 0,
    message: "",
  });
  const [logs, setLogs] = useState<JobLogEntry[]>([]);
  const [logsExpanded, setLogsExpanded] = useState(false);
  const [result, setResult] = useState<ToolResult | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);
  const [copiedLogs, setCopiedLogs] = useState(false);
  const [copiedExtra, setCopiedExtra] = useState(false);

  const sseCleanupRef = useRef<(() => void) | null>(null);
  const logEndRef = useRef<HTMLDivElement | null>(null);

  const isRunning = jobStatus === "pending" || jobStatus === "running";
  const hasMissingDeps = tool.dependencies.some(
    (d) => d.required && !d.installed
  );

  const localizedToolTitle = tToolTitle(tool.id, tool.title);
  const localizedSectionTitle = tSectionTitle(section.id, section.title);

  // Reset workspace cleanly whenever switching tools
  useEffect(() => {
    sseCleanupRef.current?.();
    sseCleanupRef.current = null;
    setValues(buildInitialValues(tool));
    setOverwriteConfirmed(false);
    setDryRunConfirmed(false);
    setSelectedIds([]);
    setPageRotations({});
    setDeletedPages([]);
    setPageOrder([]);
    setFormValues({});
    setRedactBoxes([]);
    setFrontCorners(null);
    setBackCorners(null);
    setImageRegions([]);
    setCaptureId("");
    setScreenRegion(null);
    setPdfInfoMap({});
    setInspectingFields({});
    setPreview(null);
    setShowResolvedInputs(false);
    setJobStatus("idle");
    setProgress({ current: 0, total: 100, percent: 0, message: "" });
    setLogs([]);
    setLogsExpanded(false);
    setResult(null);
    setJobError(null);
  }, [tool.id]);

  useEffect(() => {
    return () => {
      sseCleanupRef.current?.();
    };
  }, []);

  useEffect(() => {
    if (logsExpanded) {
      logEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [logs, logsExpanded]);

  // Native Tauri drag-and-drop -> local file/folder paths
  useEffect(() => {
    let active = true;
    let unlisten: (() => void) | null = null;

    subscribeDragDrop({
      onHover: (hovering) => {
        if (active) setIsDragging(hovering);
      },
      onDrop: (droppedPaths) => {
        if (!active || isRunning) return;
        const primaryField = tool.inputs.find(
          (f) =>
            f.type === "files_or_folders" ||
            f.type === "files" ||
            f.type === "file" ||
            f.type === "folder"
        );
        if (!primaryField) return;

        setOverwriteConfirmed(false);
        setDryRunConfirmed(false);
        if (
          primaryField.type === "files_or_folders" ||
          primaryField.type === "files"
        ) {
          setValues((prev) => {
            const existing = Array.isArray(prev[primaryField.name])
              ? (prev[primaryField.name] as string[])
              : [];
            return {
              ...prev,
              [primaryField.name]: [...existing, ...droppedPaths],
            };
          });
        } else {
          setValues((prev) => ({
            ...prev,
            [primaryField.name]: droppedPaths[0],
          }));
        }
      },
    }).then((fn) => {
      if (active) unlisten = fn;
      else fn();
    });

    return () => {
      active = false;
      unlisten?.();
    };
  }, [tool, isRunning]);

  // Auto-inspect fields that declare `inspector === "pdf_info"`
  const inspectedFieldNames = useMemo(
    () =>
      tool.inputs
        .filter((f) => f.inspector === "pdf_info")
        .map((f) => f.name),
    [tool]
  );

  const inspectedPathsKey = inspectedFieldNames
    .map((name) => `${name}=${String(values[name] || "")}`)
    .join("|");

  useEffect(() => {
    let cancelled = false;

    for (const fieldName of inspectedFieldNames) {
      const pathStr =
        typeof values[fieldName] === "string" ? values[fieldName].trim() : "";
      if (!pathStr) {
        setPdfInfoMap((prev) => ({ ...prev, [fieldName]: null }));
        continue;
      }

      setInspectingFields((prev) => ({ ...prev, [fieldName]: true }));
      inspectPdf(baseUrl, pathStr)
        .then((info) => {
          if (cancelled) return;
          setPdfInfoMap((prev) => ({ ...prev, [fieldName]: info }));
          if (
            info.page_count &&
            info.page_count > 0 &&
            tool.inputs.some((f) => f.name === "end_page")
          ) {
            setValues((prev) => ({
              ...prev,
              start_page: 1,
              end_page: info.page_count,
            }));
          }
        })
        .catch(() => {
          if (!cancelled) {
            setPdfInfoMap((prev) => ({ ...prev, [fieldName]: null }));
          }
        })
        .finally(() => {
          if (!cancelled) {
            setInspectingFields((prev) => ({ ...prev, [fieldName]: false }));
          }
        });
    }

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseUrl, tool.id, inspectedPathsKey]);

  const effectiveParams = useMemo(() => {
    const merged: Record<string, unknown> = {
      ...values,
      overwrite: overwriteConfirmed,
      dry_run_confirmed: dryRunConfirmed,
    };
    if (tool.ui_mode === "page_editor") {
      merged.page_rotations = pageRotations;
      if (
        deletedPages.length > 0 &&
        !String(values.delete_pages || "").trim()
      ) {
        merged.delete_pages = deletedPages;
      }
    }
    if (tool.ui_mode === "page_reorder" && pageOrder.length > 0) {
      merged.page_order = pageOrder;
    }
    if (tool.ui_mode === "pdf_form_sign") {
      merged.field_values = formValues;
    }
    if (tool.ui_mode === "pdf_redactor") {
      merged.redact_boxes = redactBoxes;
    }
    if (tool.ui_mode === "id_scanner") {
      if (frontCorners) merged.front_corners = frontCorners;
      if (backCorners) merged.back_corners = backCorners;
    }
    if (tool.ui_mode === "image_redactor") {
      merged.regions = imageRegions;
    }
    if (tool.ui_mode === "screen_ocr") {
      if (captureId) merged.capture_id = captureId;
      if (screenRegion) merged.region = screenRegion;
    }
    if (tool.ui_mode === "dry_run_table") {
      merged.selected_ids = selectedIds;
    }
    if (tool.ui_mode === "duplicate_finder") {
      merged.selected_paths = selectedIds;
    }
    return merged;
  }, [
    values,
    overwriteConfirmed,
    dryRunConfirmed,
    tool.ui_mode,
    pageRotations,
    deletedPages,
    pageOrder,
    formValues,
    redactBoxes,
    frontCorners,
    backCorners,
    imageRegions,
    captureId,
    screenRegion,
    selectedIds,
  ]);

  const previewTriggerKey = JSON.stringify({
    values,
    overwriteConfirmed,
    pageRotations,
    deletedPages,
    pageOrder,
    formValues,
    redactBoxes,
    frontCorners,
    backCorners,
    imageRegions,
    captureId,
    screenRegion,
    previewNonce,
    deps: tool.dependencies.map((d) => `${d.id}:${d.installed}`),
  });

  useEffect(() => {
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setPreviewLoading(true);
      previewTool(baseUrl, tool.id, effectiveParams)
        .then((res) => {
          if (cancelled) return;
          setPreview(res);

          if (tool.ui_mode === "dry_run_table") {
            const rows = Array.isArray(res.extra?.rows)
              ? (res.extra.rows as Record<string, unknown>[])
              : [];
            const tableType = String(res.extra?.table_type || "");
            const autoIds = rows
              .filter((r) =>
                tableType === "rename"
                  ? Boolean(r.changed) && !r.conflict
                  : true
              )
              .map((r) => String(r.id));
            setSelectedIds(autoIds);
          } else if (tool.ui_mode === "duplicate_finder") {
            const groups = Array.isArray(res.extra?.groups)
              ? (res.extra.groups as {
                  files: { path: string; recommended_keep: boolean }[];
                }[])
              : [];
            const rec: string[] = [];
            for (const g of groups) {
              for (const f of g.files) {
                if (!f.recommended_keep) rec.push(f.path);
              }
            }
            setSelectedIds(rec);
          }
        })
        .catch(() => {
          if (!cancelled) setPreview(null);
        })
        .finally(() => {
          if (!cancelled) setPreviewLoading(false);
        });
    }, 160);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseUrl, tool.id, previewTriggerKey]);

  const handleFieldChange = (name: string, val: unknown) => {
    setOverwriteConfirmed(false);
    setDryRunConfirmed(false);
    setValues((prev) => {
      const next = { ...prev, [name]: val };
      saveToolPrefs(tool.id, tool.inputs, next);
      return next;
    });
    if (name === "pdf_path") {
      setPageRotations({});
      setDeletedPages([]);
      setPageOrder([]);
      setFormValues({});
      setRedactBoxes([]);
    }
    if (name === "image_path") {
      setImageRegions([]);
    }
  };

  const handleReset = () => {
    if (isRunning) return;
    setValues(buildInitialValues(tool));
    setOverwriteConfirmed(false);
    setDryRunConfirmed(false);
    setSelectedIds([]);
    setPageRotations({});
    setDeletedPages([]);
    setPageOrder([]);
    setFormValues({});
    setRedactBoxes([]);
    setFrontCorners(null);
    setBackCorners(null);
    setImageRegions([]);
    setCaptureId("");
    setScreenRegion(null);
    setPdfInfoMap({});
    setJobStatus("idle");
    setLogs([]);
    setLogsExpanded(false);
    setResult(null);
    setJobError(null);
    setProgress({ current: 0, total: 100, percent: 0, message: "" });
  };

  const needsOverwriteAck = Boolean(
    tool.supports_overwrite_prompt &&
      preview?.output_exists &&
      !overwriteConfirmed
  );
  const needsDryRunAck = Boolean(
    tool.requires_preview_confirmation && !dryRunConfirmed
  );
  const needsSelection =
    (tool.ui_mode === "dry_run_table" || tool.ui_mode === "duplicate_finder") &&
    selectedIds.length === 0;

  const canRun = Boolean(
    !isRunning &&
      !hasMissingDeps &&
      preview?.valid &&
      !needsOverwriteAck &&
      !needsDryRunAck &&
      !needsSelection
  );

  const handleRun = async () => {
    if (!canRun) return;
    sseCleanupRef.current?.();
    sseCleanupRef.current = null;

    setJobStatus("pending");
    setLogs([]);
    setResult(null);
    setJobError(null);
    setProgress({
      current: 0,
      total: 100,
      percent: 2,
      message: t("workspace.processingLocally"),
    });

    try {
      const { job_id } = await runTool(baseUrl, tool.id, effectiveParams);

      sseCleanupRef.current = subscribeJobEvents(baseUrl, job_id, {
        onStatus: (status) => {
          if (status === "running") setJobStatus("running");
        },
        onLog: (entry) => {
          setLogs((prev) => [...prev, entry]);
        },
        onProgress: (prog) => {
          setProgress(prog);
        },
        onComplete: (res) => {
          setResult(res);
          setJobStatus("succeeded");
          setProgress({
            current: 100,
            total: 100,
            percent: 100,
            message: t("workspace.statusCompleted"),
          });
          setOverwriteConfirmed(false);
          setDryRunConfirmed(false);
          setPreviewNonce((n) => n + 1);

          if (
            tool.ui_mode === "screen_ocr" &&
            typeof res.metrics?.extracted_text === "string" &&
            res.metrics.extracted_text.trim()
          ) {
            navigator.clipboard
              .writeText(res.metrics.extracted_text)
              .catch(() => {});
          }
        },
        onError: (errMsg) => {
          setJobError(errMsg);
          setJobStatus("failed");
          setLogsExpanded(true);
        },
      });
    } catch (err) {
      setJobError(err instanceof Error ? err.message : String(err));
      setJobStatus("failed");
      setLogsExpanded(true);
    }
  };

  const handleCopyLogs = async () => {
    const text = logs
      .map(
        (l) =>
          `[${formatLogTime(l.timestamp)}] [${l.level.toUpperCase()}] ${l.message}`
      )
      .join("\n");
    try {
      await navigator.clipboard.writeText(text);
      setCopiedLogs(true);
      window.setTimeout(() => setCopiedLogs(false), 1800);
    } catch {
      // ignore
    }
  };

  const isRecycleTool =
    tool.id === "duplicate_file_finder" || tool.id === "empty_junk_cleaner";

  const copyableTextResult =
    typeof result?.metrics?.fixed_text === "string"
      ? result.metrics.fixed_text
      : typeof result?.metrics?.extracted_text === "string"
        ? result.metrics.extracted_text
        : null;

  const fixedPreviewText =
    typeof preview?.extra?.fixed_preview === "string"
      ? preview.extra.fixed_preview
      : null;

  const hideFields = tool.ui_mode === "qr_generator" ? ["qr_type"] : [];

  const hasVisibleFileInputs = tool.inputs.some(
    (f) =>
      !hideFields.includes(f.name) &&
      FILE_INPUT_TYPES.includes(f.type) &&
      isFieldVisible(f, values)
  );

  const hasVisibleOptionInputs = tool.inputs.some(
    (f) =>
      !hideFields.includes(f.name) &&
      !FILE_INPUT_TYPES.includes(f.type) &&
      isFieldVisible(f, values)
  );

  const primaryOutputPath = preview?.output_paths[0] || "";

  const statusLineLabel =
    jobStatus === "idle"
      ? t("workspace.statusIdle")
      : jobStatus === "succeeded"
        ? t("workspace.statusCompleted")
        : jobStatus === "failed"
          ? t("workspace.statusFailed")
          : t("workspace.statusRunning", {
              percent: Math.round(progress.percent),
            });

  return (
    <div className="relative flex min-h-full flex-col px-page-margin py-gutter-xl">
      {/* Drag-and-Drop Overlay */}
      {isDragging && (
        <div className="pointer-events-none fixed inset-4 z-40 flex items-center justify-center rounded-lg border-2 border-dashed border-accent bg-surface/90">
          <div className="space-y-2 text-center">
            <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-md border border-outline-variant bg-surface-container-high text-on-surface">
              <FolderOpen className="h-5 w-5" />
            </div>
            <p className="text-title-md text-on-surface">
              {t("workspace.dropOverlayTitle", { tool: localizedToolTitle })}
            </p>
            <p className="text-body-sm text-on-surface-variant">
              {t("workspace.dropOverlaySubtitle")}
            </p>
          </div>
        </div>
      )}

      {/* Clean Top Bar (Stitch ToolWorkspace header) */}
      <header className="mx-auto mb-gutter-xl flex w-full max-w-3xl items-center justify-between gap-4 border-b border-outline-variant pb-gutter-lg">
        <nav className="flex min-w-0 items-center gap-2" aria-label="Breadcrumb">
          <button
            type="button"
            onClick={onBack}
            className="inline-flex shrink-0 items-center gap-1.5 text-body-md text-on-surface-variant transition-colors duration-state-change hover:text-on-surface"
          >
            <ArrowLeft className="h-4 w-4 rtl:rotate-180" />
            <span>{localizedSectionTitle}</span>
          </button>
          <span
            className="text-body-md text-on-surface-variant"
            aria-hidden="true"
          >
            /
          </span>
          <h1 className="truncate text-title-md text-on-surface">
            {localizedToolTitle}
          </h1>
        </nav>

        <div className="flex shrink-0 items-center gap-gutter-sm">
          <button
            type="button"
            onClick={() => onToggleFavorite(tool.id)}
            aria-label={
              isFavorite
                ? t("workspace.removeFavorite")
                : t("workspace.addFavorite")
            }
            title={
              isFavorite
                ? t("workspace.removeFavorite")
                : t("workspace.addFavorite")
            }
            className={cn(
              "inline-flex h-8 w-8 items-center justify-center rounded transition-colors duration-state-change hover:bg-surface-container-high focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
              isFavorite
                ? "text-warning"
                : "text-on-surface-variant hover:text-warning"
            )}
          >
            <Star className={cn("h-4 w-4", isFavorite && "fill-warning")} />
          </button>

          <Button
            variant="ghost"
            size="sm"
            onClick={handleReset}
            disabled={isRunning}
          >
            {t("workspace.reset")}
          </Button>
        </div>
      </header>

      {/* Centered Breathable Workspace (max-w-3xl) */}
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-gutter-xl pb-10">
        {hasMissingDeps && (
          <MissingDependencyCard
            baseUrl={baseUrl}
            dependencies={tool.dependencies}
            onInstalled={() => {
              onPluginsChanged();
              setPreviewNonce((n) => n + 1);
            }}
          />
        )}

        {/* Top Card: Primary File/Folder Inputs (or full form when no file inputs exist) */}
        {hasVisibleFileInputs ? (
          <section
            className="flex flex-col gap-gutter-lg rounded-md border border-outline-variant bg-surface-container p-gutter-xl"
            aria-label="Input files"
          >
            <DynamicToolForm
              toolId={tool.id}
              inputs={tool.inputs}
              values={values}
              onChange={handleFieldChange}
              pdfInfoMap={pdfInfoMap}
              inspectingFields={inspectingFields}
              isDragging={isDragging}
              disabled={isRunning}
              defaultOutputPath={primaryOutputPath || undefined}
              hideFields={hideFields}
              onlyTypes={FILE_INPUT_TYPES}
            />
          </section>
        ) : (
          <section
            className="flex flex-col gap-gutter-lg rounded-md border border-outline-variant bg-surface-container p-gutter-xl"
            aria-label="Tool inputs"
          >
            {tool.ui_mode === "qr_generator" && (
              <QrModeTabs
                qrType={String(values.qr_type || "url")}
                onSelectType={(nextType) =>
                  handleFieldChange("qr_type", nextType)
                }
                disabled={isRunning}
              />
            )}
            <DynamicToolForm
              toolId={tool.id}
              inputs={tool.inputs}
              values={values}
              onChange={handleFieldChange}
              pdfInfoMap={pdfInfoMap}
              inspectingFields={inspectingFields}
              isDragging={isDragging}
              disabled={isRunning}
              defaultOutputPath={primaryOutputPath || undefined}
              hideFields={hideFields}
            />
          </section>
        )}

        {/* Middle Section: Options (for file-based tools) */}
        {hasVisibleFileInputs && hasVisibleOptionInputs && (
          <section
            className="flex flex-col gap-gutter-lg px-gutter-xs"
            aria-label="Tool options"
          >
            <DynamicToolForm
              toolId={tool.id}
              inputs={tool.inputs}
              values={values}
              onChange={handleFieldChange}
              pdfInfoMap={pdfInfoMap}
              inspectingFields={inspectingFields}
              isDragging={isDragging}
              disabled={isRunning}
              defaultOutputPath={primaryOutputPath || undefined}
              hideFields={hideFields}
              excludeTypes={FILE_INPUT_TYPES}
            />
          </section>
        )}

        {/* Specialized Interactive Editors & Previews (all 14 ToolUiModes preserved) */}
        {tool.ui_mode === "qr_generator" && (
          <QrLivePreviewCard preview={preview} />
        )}

        {tool.ui_mode === "page_editor" && (
          <PdfPageEditorPanel
            baseUrl={baseUrl}
            pdfPath={String(values.pdf_path || "")}
            pageRotations={pageRotations}
            deletedPages={deletedPages}
            onUpdateRotations={(next) => {
              setOverwriteConfirmed(false);
              setPageRotations(next);
            }}
            onUpdateDeletedPages={(next) => {
              setOverwriteConfirmed(false);
              setDeletedPages(next);
              setValues((prev) => ({
                ...prev,
                delete_pages: next.join(", "),
              }));
            }}
            disabled={isRunning}
          />
        )}

        {tool.ui_mode === "page_reorder" && (
          <PdfPageReorderPanel
            baseUrl={baseUrl}
            pdfPath={String(values.pdf_path || "")}
            pageOrder={pageOrder}
            onChangeOrder={(next) => {
              setPageOrder(next);
              setValues((prev) => ({
                ...prev,
                page_order: next.join(", "),
              }));
            }}
            disabled={isRunning}
          />
        )}

        {tool.ui_mode === "pdf_annotator" && (
          <PdfClickPlacementCard
            baseUrl={baseUrl}
            pdfPath={String(values.pdf_path || "")}
            pageNumber={Number(values.page_number || 1)}
            xPct={Number(values.x_percent ?? 12)}
            yPct={Number(values.y_percent ?? 12)}
            label={String(values.text || "Text Box").slice(0, 24)}
            onPlace={(x, y) => {
              handleFieldChange("x_percent", x);
              handleFieldChange("y_percent", y);
            }}
          />
        )}

        {tool.ui_mode === "pdf_form_sign" && (
          <PdfFormSignPanel
            baseUrl={baseUrl}
            pdfPath={String(values.pdf_path || "")}
            fieldValues={formValues}
            onChangeFieldValues={setFormValues}
            sigPage={Number(values.signature_page || 1)}
            sigX={Number(values.sig_x_percent ?? 62)}
            sigY={Number(values.sig_y_percent ?? 78)}
            hasSignature={Boolean(String(values.signature_path || "").trim())}
            onPlaceSignature={(x, y) => {
              handleFieldChange("sig_x_percent", x);
              handleFieldChange("sig_y_percent", y);
            }}
            disabled={isRunning}
          />
        )}

        {tool.ui_mode === "pdf_redactor" && (
          <PdfVisualRedactorPanel
            baseUrl={baseUrl}
            pdfPath={String(values.pdf_path || "")}
            boxes={redactBoxes}
            onChangeBoxes={setRedactBoxes}
            disabled={isRunning}
          />
        )}

        {tool.ui_mode === "id_scanner" && (
          <IdCardScannerPanel
            baseUrl={baseUrl}
            frontPath={String(values.front_path || "")}
            backPath={String(values.back_path || "")}
            frontCorners={frontCorners}
            backCorners={backCorners}
            onChangeFrontCorners={setFrontCorners}
            onChangeBackCorners={setBackCorners}
            disabled={isRunning}
          />
        )}

        {tool.ui_mode === "image_redactor" && (
          <ImageBlurPixelatePanel
            baseUrl={baseUrl}
            imagePath={String(values.image_path || "")}
            regions={imageRegions}
            onChangeRegions={setImageRegions}
            disabled={isRunning}
          />
        )}

        {tool.ui_mode === "screen_ocr" && (
          <ScreenRegionOcrPanel
            baseUrl={baseUrl}
            captureId={captureId}
            region={screenRegion}
            extractedText={
              typeof result?.metrics?.extracted_text === "string"
                ? result.metrics.extracted_text
                : ""
            }
            onCaptured={(cid, reg) => {
              setCaptureId(cid);
              setScreenRegion(reg);
            }}
            onChangeRegion={setScreenRegion}
            disabled={isRunning}
          />
        )}

        {tool.ui_mode === "dry_run_table" && (
          <DryRunPreviewPanel
            preview={preview}
            selectedIds={selectedIds}
            onChangeSelectedIds={(ids) => {
              setSelectedIds(ids);
              setDryRunConfirmed(false);
            }}
            disabled={isRunning}
          />
        )}

        {tool.ui_mode === "duplicate_finder" && (
          <DuplicateFinderPanel
            preview={preview}
            selectedPaths={selectedIds}
            onChangeSelectedPaths={(paths) => {
              setSelectedIds(paths);
              setDryRunConfirmed(false);
            }}
            disabled={isRunning}
          />
        )}

        {tool.ui_mode === "disk_analyzer" && (
          <DiskAnalyzerPanel result={result} />
        )}

        {tool.ui_mode === "pdf_compare" && (
          <PdfCompareResultPanel result={result} />
        )}

        {/* Live Arabic Text Fixer Preview */}
        {fixedPreviewText && (
          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle>{t("workspace.liveArabicPreview")}</CardTitle>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={async () => {
                  await navigator.clipboard.writeText(fixedPreviewText);
                  setCopiedExtra(true);
                  window.setTimeout(() => setCopiedExtra(false), 1600);
                }}
              >
                {copiedExtra ? (
                  <Check className="h-3.5 w-3.5 text-success" />
                ) : (
                  <Copy className="h-3.5 w-3.5" />
                )}
                {copiedExtra ? t("workspace.copied") : t("workspace.copy")}
              </Button>
            </CardHeader>
            <CardContent>
              <div
                dir="auto"
                className="max-h-44 overflow-auto whitespace-pre-wrap rounded border border-outline-variant bg-surface p-3 text-body-md text-on-surface"
              >
                {fixedPreviewText}
              </div>
            </CardContent>
          </Card>
        )}

        {/* Resolved Multi-File Sequence (Collapsible, strict LTR filenames) */}
        {preview &&
          preview.resolved_inputs.length > 1 &&
          tool.ui_mode === "standard" && (
            <div className="rounded border border-outline-variant bg-surface-container px-gutter-lg py-gutter-sm">
              <button
                type="button"
                onClick={() => setShowResolvedInputs((v) => !v)}
                className="flex w-full items-center justify-between text-body-sm text-on-surface-variant hover:text-on-surface"
              >
                <span>
                  {t("workspace.resolvedSequence", {
                    count: preview.resolved_inputs.length,
                  })}
                </span>
                {showResolvedInputs ? (
                  <ChevronDown className="h-3.5 w-3.5" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5 rtl:rotate-180" />
                )}
              </button>
              {showResolvedInputs && (
                <ol
                  dir="ltr"
                  className="mt-2 max-h-40 space-y-1 overflow-y-auto border-t border-outline-variant pt-2 text-left font-mono text-mono-sm text-on-surface-variant"
                >
                  {preview.resolved_inputs.map((f, i) => (
                    <li key={`${f}-${i}`} className="truncate" title={f}>
                      {i + 1}. {getBaseName(f)}
                    </li>
                  ))}
                </ol>
              )}
            </div>
          )}

        {/* Validation Errors / Safety Confirmation Strips */}
        {preview && preview.errors.length > 0 && (
          <div className="space-y-1 rounded-md border border-error/40 bg-error/10 px-gutter-lg py-gutter-md">
            {preview.errors.map((err, i) => (
              <div
                key={i}
                className="flex items-start gap-2 text-body-sm text-error"
              >
                <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{err}</span>
              </div>
            ))}
          </div>
        )}

        {tool.requires_preview_confirmation && preview?.valid && (
          <div className="space-y-2.5 rounded-md border border-warning/40 bg-warning/10 px-gutter-lg py-gutter-md">
            <div className="flex items-start gap-2 text-body-sm text-on-surface">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
              <div>
                <p className="font-medium">
                  {isRecycleTool
                    ? t("workspace.dryRunReadyRecycle", {
                        count: selectedIds.length,
                      })
                    : t("workspace.dryRunReadyApply", {
                        count: selectedIds.length,
                      })}
                </p>
                <p className="mt-0.5 text-on-surface-variant">
                  {t("workspace.dryRunHint")}
                </p>
              </div>
            </div>
            <label className="flex cursor-pointer select-none items-center gap-2 text-label-sm text-on-surface">
              <input
                type="checkbox"
                checked={dryRunConfirmed}
                disabled={isRunning || selectedIds.length === 0}
                onChange={(e) => setDryRunConfirmed(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-outline accent-accent"
              />
              {t("workspace.dryRunCheckbox")}
            </label>
          </div>
        )}

        {tool.supports_overwrite_prompt && preview?.output_exists && (
          <div className="space-y-2.5 rounded-md border border-warning/40 bg-warning/10 px-gutter-lg py-gutter-md">
            <div className="flex items-start gap-2 text-body-sm text-on-surface">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
              <div>
                <p className="font-medium">{t("workspace.overwriteTitle")}</p>
                <p className="mt-0.5 text-on-surface-variant">
                  {t("workspace.overwriteHint")}
                </p>
              </div>
            </div>
            <label className="flex cursor-pointer select-none items-center gap-2 text-label-sm text-on-surface">
              <input
                type="checkbox"
                checked={overwriteConfirmed}
                disabled={isRunning}
                onChange={(e) => setOverwriteConfirmed(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-outline accent-accent"
              />
              {t("workspace.overwriteCheckbox")}
            </label>
          </div>
        )}

        {preview &&
          preview.warnings
            .filter(() => !preview.output_exists)
            .map((warn, i) => (
              <div
                key={i}
                className="flex items-start gap-2 rounded-md border border-warning/35 bg-warning/10 px-gutter-lg py-gutter-sm text-body-sm text-warning"
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{warn}</span>
              </div>
            ))}

        {/* Bottom Action Bar (Stitch card-action, strict LTR output path) */}
        <article className="flex flex-wrap items-center justify-between gap-4 rounded-md border border-outline-variant bg-surface-container px-gutter-xl py-gutter-md">
          <div className="min-w-0 flex-1">
            {previewLoading ? (
              <span className="inline-flex items-center gap-2 font-mono text-mono-sm text-on-surface-variant">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                {t("workspace.resolvingOutput")}
              </span>
            ) : primaryOutputPath ? (
              <div
                className="flex min-w-0 items-center gap-1.5 text-on-surface-variant"
                title={primaryOutputPath}
              >
                <span className="shrink-0 text-body-sm">
                  {t("workspace.outputPrefix")}
                </span>
                <span
                  dir="ltr"
                  className="min-w-0 truncate text-left font-mono text-mono-sm"
                >
                  {primaryOutputPath}
                </span>
              </div>
            ) : (
              <p className="truncate text-body-sm text-on-surface-variant">
                {preview?.summary || t("workspace.nonDestructiveDefault")}
              </p>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <Button
              variant={isRecycleTool ? "destructive" : "default"}
              disabled={!canRun}
              onClick={handleRun}
            >
              {isRunning ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  {t("workspace.running")}
                </>
              ) : hasMissingDeps ? (
                t("workspace.installPluginFirst")
              ) : needsDryRunAck ? (
                t("workspace.confirmPreview")
              ) : needsOverwriteAck ? (
                t("workspace.confirmOverwrite")
              ) : isRecycleTool ? (
                <>
                  <Trash2 className="h-3.5 w-3.5" />
                  {t("workspace.moveToRecycleBin", {
                    count: selectedIds.length,
                  })}
                </>
              ) : (
                localizedToolTitle
              )}
            </Button>
          </div>
        </article>

        {/* Running Progress Strip */}
        {isRunning && (
          <div className="flex flex-col gap-2">
            <Progress value={progress.percent} />
            <div className="flex items-center justify-between text-body-sm text-on-surface-variant">
              <span className="truncate">
                {progress.message || t("workspace.processingLocally")}
              </span>
              <span className="font-mono tabular-nums">
                {Math.round(progress.percent)}%
              </span>
            </div>
          </div>
        )}

        {/* Collapsed Single-Line Status / Log Bar + Inline Success / Error Strip */}
        <div className="flex flex-col gap-gutter-sm">
          <div className="flex items-center justify-between">
            <button
              type="button"
              aria-expanded={logsExpanded}
              onClick={() => setLogsExpanded((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded px-2 py-1 text-body-sm text-on-surface-variant transition-colors duration-state-change hover:text-on-surface"
            >
              <span>
                {statusLineLabel} · {t("workspace.viewLogs")}{" "}
                {logsExpanded ? "▴" : "▾"}
              </span>
            </button>

            {logsExpanded && logs.length > 0 && (
              <button
                type="button"
                onClick={handleCopyLogs}
                className="inline-flex items-center gap-1 text-body-sm text-on-surface-variant transition-colors duration-state-change hover:text-on-surface"
              >
                <Copy className="h-3 w-3" />
                {copiedLogs ? t("workspace.copied") : t("workspace.copyLogs")}
              </button>
            )}
          </div>

          {/* Live SSE Log Console — strictly LTR & left-aligned */}
          {logsExpanded && (
            <div
              dir="ltr"
              className="max-h-56 overflow-y-auto rounded border border-outline-variant bg-surface-container p-gutter-md text-left font-mono text-mono-sm text-on-surface-variant"
            >
              {logs.length === 0 ? (
                <p>{t("workspace.noLogs")}</p>
              ) : (
                <div className="space-y-1">
                  {logs.map((entry, idx) => (
                    <div key={idx} className="flex items-start gap-2">
                      <span className="shrink-0 opacity-60">
                        [{formatLogTime(entry.timestamp)}]
                      </span>
                      <span
                        className={cn(
                          "break-words",
                          entry.level === "error"
                            ? "text-error"
                            : entry.level === "warning"
                              ? "text-warning"
                              : entry.level === "success"
                                ? "text-on-success-container"
                                : "text-on-surface-variant"
                        )}
                      >
                        {entry.message}
                      </span>
                    </div>
                  ))}
                  <div ref={logEndRef} />
                </div>
              )}
            </div>
          )}

          {/* Inline Error Strip */}
          {jobStatus === "failed" && jobError && (
            <div className="flex items-start gap-2.5 rounded-md border border-error/40 bg-error/10 px-gutter-lg py-gutter-md text-body-md text-error">
              <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span className="break-words">{jobError}</span>
            </div>
          )}

          {/* Inline Success Strip */}
          {jobStatus === "succeeded" && result && (
            <div className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-success-container px-gutter-lg py-gutter-md">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="flex min-w-0 items-center gap-2.5">
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-on-success-container" />
                  <div className="min-w-0">
                    <p className="text-body-md text-on-success-container">
                      {result.summary}
                    </p>
                    {typeof result.metrics?.before_bytes === "number" &&
                    typeof result.metrics?.after_bytes === "number" ? (
                      <p
                        dir="ltr"
                        className="text-left font-mono text-body-sm text-on-success-container/80"
                      >
                        {formatBytes(result.metrics.before_bytes)} →{" "}
                        {formatBytes(result.metrics.after_bytes)}
                      </p>
                    ) : typeof result.metrics?.output_size_bytes ===
                      "number" ? (
                      <p
                        dir="ltr"
                        className="text-left font-mono text-body-sm text-on-success-container/80"
                      >
                        {formatBytes(result.metrics.output_size_bytes)}
                      </p>
                    ) : null}
                  </div>
                </div>

                <div className="flex shrink-0 flex-wrap items-center gap-gutter-sm">
                  {copyableTextResult && (
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={async () => {
                        await navigator.clipboard.writeText(copyableTextResult);
                        setCopiedExtra(true);
                        window.setTimeout(() => setCopiedExtra(false), 1600);
                      }}
                    >
                      <Copy className="h-3.5 w-3.5" />
                      {copiedExtra
                        ? t("workspace.copied")
                        : t("workspace.copyText")}
                    </Button>
                  )}
                  {result.output_paths[0] && (
                    <>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => revealInExplorer(result.output_paths[0])}
                      >
                        <FolderOpen className="h-3.5 w-3.5" />
                        {t("workspace.showInExplorer")}
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => openPathInOs(result.output_paths[0])}
                      >
                        {t("workspace.openFile")}
                      </Button>
                    </>
                  )}
                </div>
              </div>

              {result.output_paths.length > 1 && (
                <div className="flex flex-col gap-1.5 border-t border-outline-variant/60 pt-2">
                  {result.output_paths.slice(1).map((outPath) => (
                    <div
                      key={outPath}
                      className="flex items-center justify-between gap-3 text-on-success-container/90"
                    >
                      <span
                        dir="ltr"
                        className="min-w-0 flex-1 truncate text-left font-mono text-mono-sm"
                      >
                        {outPath}
                      </span>
                      <div className="flex shrink-0 gap-1.5">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => revealInExplorer(outPath)}
                        >
                          {t("workspace.show")}
                        </Button>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => openPathInOs(outPath)}
                        >
                          {t("workspace.open")}
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
