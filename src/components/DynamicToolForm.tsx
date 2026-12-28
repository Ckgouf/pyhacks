import React, { useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Eye,
  EyeOff,
  FileText,
  FolderOpen,
  FolderPlus,
  Lock,
  Upload,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { useI18n } from "@/i18n";
import {
  pickFolder,
  pickMultipleFiles,
  pickSaveFile,
  pickSingleFile,
} from "@/lib/tauri";
import { cn, formatBytes, getBaseName } from "@/lib/utils";
import type { PdfInfo, ToolInputField } from "@/types/api";

interface DynamicToolFormProps {
  toolId: string;
  inputs: ToolInputField[];
  values: Record<string, unknown>;
  onChange: (name: string, value: unknown) => void;
  pdfInfoMap: Record<string, PdfInfo | null>;
  inspectingFields: Record<string, boolean>;
  isDragging: boolean;
  disabled?: boolean;
  defaultOutputPath?: string;
  hideFields?: string[];
  onlyTypes?: ToolInputField["type"][];
  excludeTypes?: ToolInputField["type"][];
}

const LTR_TEXT_FIELD_NAMES = new Set([
  "expected_hash",
  "vcard_email",
  "vcard_url",
  "vcard_phone",
  "page_range",
  "page_order",
  "delete_pages",
  "insert_page_range",
  "start_time",
  "end_time",
  "extension_filter",
  "extra_patterns",
  "format_template",
]);

export function isFieldVisible(
  field: ToolInputField,
  values: Record<string, unknown>
): boolean {
  if (!field.visible_when) return true;
  for (const [depName, expected] of Object.entries(field.visible_when)) {
    const actual = values[depName];
    if (Array.isArray(expected)) {
      if (!expected.includes(actual)) return false;
    } else if (actual !== expected) {
      return false;
    }
  }
  return true;
}

export const DynamicToolForm: React.FC<DynamicToolFormProps> = ({
  toolId,
  inputs,
  values,
  onChange,
  pdfInfoMap,
  inspectingFields,
  isDragging,
  disabled = false,
  defaultOutputPath,
  hideFields = [],
  onlyTypes,
  excludeTypes,
}) => {
  const { t, tFieldLabel } = useI18n();
  const [revealedPasswords, setRevealedPasswords] = useState<
    Record<string, boolean>
  >({});

  const visibleInputs = inputs.filter((f) => {
    if (hideFields.includes(f.name)) return false;
    if (!isFieldVisible(f, values)) return false;
    if (onlyTypes && !onlyTypes.includes(f.type)) return false;
    if (excludeTypes && excludeTypes.includes(f.type)) return false;
    return true;
  });

  if (visibleInputs.length === 0) return null;

  return (
    <div className="flex flex-col gap-gutter-lg">
      {visibleInputs.map((field) => {
        const value = values[field.name];
        const fieldLabel = tFieldLabel(toolId, field.name, field.label);

        if (field.type === "file") {
          const pathStr = typeof value === "string" ? value : "";
          const pdfInfo = pdfInfoMap[field.name];
          const isInspecting = Boolean(inspectingFields[field.name]);

          const handleBrowse = async () => {
            if (disabled) return;
            const picked = await pickSingleFile(
              field.accept,
              `Select ${field.label}`
            );
            if (picked) onChange(field.name, picked);
          };

          const acceptHint = field.accept?.length
            ? field.accept.map((e) => `.${e}`).join(", ")
            : "file";

          return (
            <div key={field.name} className="flex flex-col gap-gutter-md">
              <div className="flex items-center justify-between">
                <span className="text-label-lg text-on-surface">
                  {fieldLabel}
                  {field.required && (
                    <span className="ms-1 text-on-surface-variant">*</span>
                  )}
                </span>
                {pathStr && (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => onChange(field.name, "")}
                    className="inline-flex items-center gap-1 text-body-sm text-on-surface-variant transition-colors duration-state-change hover:text-on-surface"
                  >
                    <X className="h-3.5 w-3.5" />
                    {t("workspace.clear")}
                  </button>
                )}
              </div>

              <div
                role="button"
                tabIndex={disabled ? -1 : 0}
                onClick={handleBrowse}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    handleBrowse();
                  }
                }}
                className={cn(
                  "flex cursor-pointer flex-col items-center justify-center gap-gutter-sm rounded border border-dashed bg-surface px-gutter-xl py-gutter-xl text-center transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                  isDragging
                    ? "border-accent bg-accent-subtle/30"
                    : "border-outline hover:border-accent"
                )}
              >
                <span className="inline-flex h-9 w-9 items-center justify-center rounded border border-outline-variant bg-surface-container-high text-on-surface-variant">
                  <Upload className="h-4 w-4" />
                </span>
                <p className="text-body-md text-on-surface">
                  {t("workspace.dropSingle", { accept: acceptHint })}{" "}
                  <span className="font-medium text-accent">
                    {t("workspace.browse")}
                  </span>
                </p>
                {field.description && (
                  <p className="text-body-sm text-on-surface-variant">
                    {field.description}
                  </p>
                )}
              </div>

              {pathStr && (
                <div className="flex items-center justify-between gap-4 rounded border border-outline-variant bg-surface px-gutter-lg py-gutter-md">
                  <div className="flex min-w-0 flex-1 items-center gap-gutter-md">
                    <FileText className="h-4 w-4 shrink-0 text-on-surface-variant" />
                    <div className="flex min-w-0 flex-1 flex-col">
                      <span
                        dir="ltr"
                        className="truncate text-left text-body-md text-on-surface"
                        title={pathStr}
                      >
                        {getBaseName(pathStr)}
                      </span>
                      {isInspecting ? (
                        <span className="text-body-sm text-on-surface-variant">
                          {t("workspace.readingMetadata")}
                        </span>
                      ) : pdfInfo && !pdfInfo.error ? (
                        <span className="truncate font-mono text-body-sm text-on-surface-variant tabular-nums">
                          {[
                            pdfInfo.page_count !== null
                              ? pdfInfo.page_count === 1
                                ? t("workspace.pageSingular")
                                : t("workspace.pagePlural", {
                                    count: pdfInfo.page_count,
                                  })
                              : null,
                            pdfInfo.outline_count > 0
                              ? t("workspace.bookmarks", {
                                  count: pdfInfo.outline_count,
                                })
                              : null,
                            formatBytes(pdfInfo.file_size_bytes),
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                      ) : (
                        <span
                          dir="ltr"
                          className="truncate text-left font-mono text-body-sm text-on-surface-variant"
                        >
                          {pathStr}
                        </span>
                      )}
                    </div>
                  </div>

                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => onChange(field.name, "")}
                    aria-label={t("workspace.removeFile")}
                    className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded text-on-surface-variant transition-colors duration-state-change hover:bg-surface-container-high hover:text-error"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              )}

              {!isInspecting && pdfInfo?.error && (
                <div className="flex items-center gap-2 rounded border border-error/40 bg-error/10 px-3 py-2 text-body-sm text-error">
                  {pdfInfo.is_encrypted ? (
                    <Lock className="h-3.5 w-3.5 shrink-0" />
                  ) : (
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                  )}
                  <span>{pdfInfo.error}</span>
                </div>
              )}
            </div>
          );
        }

        if (field.type === "folder") {
          const pathStr = typeof value === "string" ? value : "";
          return (
            <div key={field.name} className="flex flex-col gap-1.5">
              <div className="flex items-center justify-between">
                <label className="text-label-lg text-on-surface">
                  {fieldLabel}
                  {field.required && (
                    <span className="ms-1 text-on-surface-variant">*</span>
                  )}
                </label>
                {pathStr && (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => onChange(field.name, "")}
                    className="inline-flex items-center gap-1 text-body-sm text-on-surface-variant hover:text-on-surface"
                  >
                    <X className="h-3.5 w-3.5" />
                    {t("workspace.clear")}
                  </button>
                )}
              </div>
              <div className="flex gap-gutter-sm">
                <Input
                  dir="ltr"
                  value={pathStr}
                  disabled={disabled}
                  onChange={(e) => onChange(field.name, e.target.value)}
                  placeholder={t("workspace.folderPlaceholder")}
                  className="bg-surface text-left font-mono text-mono-sm"
                />
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={disabled}
                  className="h-9 shrink-0"
                  onClick={async () => {
                    const folder = await pickFolder(`Select ${field.label}`);
                    if (folder) onChange(field.name, folder);
                  }}
                >
                  <FolderOpen className="h-3.5 w-3.5" />
                  {t("workspace.browse")}
                </Button>
              </div>
              {field.description && (
                <p className="text-body-sm text-on-surface-variant">
                  {field.description}
                </p>
              )}
            </div>
          );
        }

        if (field.type === "files_or_folders" || field.type === "files") {
          const items = Array.isArray(value) ? (value as string[]) : [];

          const appendPaths = (newPaths: string[]) => {
            if (newPaths.length === 0) return;
            onChange(field.name, [...items, ...newPaths]);
          };

          const moveItem = (index: number, delta: number) => {
            const target = index + delta;
            if (target < 0 || target >= items.length) return;
            const next = [...items];
            const [moved] = next.splice(index, 1);
            next.splice(target, 0, moved);
            onChange(field.name, next);
          };

          const removeItem = (index: number) => {
            onChange(
              field.name,
              items.filter((_, i) => i !== index)
            );
          };

          const handleBrowseFiles = async () => {
            if (disabled) return;
            const picked = await pickMultipleFiles(
              field.accept,
              `Add ${field.label}`
            );
            appendPaths(picked);
          };

          const handleBrowseFolder = async (e: React.MouseEvent) => {
            e.stopPropagation();
            if (disabled) return;
            const folder = await pickFolder("Add Folder");
            if (folder) appendPaths([folder]);
          };

          return (
            <div key={field.name} className="flex flex-col gap-gutter-lg">
              {/* Crisp Dashed Dropzone matching Stitch ToolWorkspace */}
              <div
                role="button"
                tabIndex={disabled ? -1 : 0}
                onClick={handleBrowseFiles}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    handleBrowseFiles();
                  }
                }}
                className={cn(
                  "flex cursor-pointer flex-col items-center justify-center gap-gutter-sm rounded border border-dashed bg-surface px-gutter-xl py-gutter-xl text-center transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                  isDragging
                    ? "border-accent bg-accent-subtle/30"
                    : "border-outline hover:border-accent"
                )}
              >
                <span className="inline-flex h-9 w-9 items-center justify-center rounded border border-outline-variant bg-surface-container-high text-on-surface-variant">
                  <Upload className="h-4 w-4" />
                </span>
                <p className="text-body-md text-on-surface">
                  {field.type === "files_or_folders"
                    ? t("workspace.dropFilesOrFolders")
                    : t("workspace.dropFiles")}{" "}
                  <span className="font-medium text-accent">
                    {t("workspace.browse")}
                  </span>
                </p>
                <p className="text-body-sm text-on-surface-variant">
                  {t("workspace.filesSequenceHint")}
                </p>
                {field.type === "files_or_folders" && (
                  <div className="pt-1">
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      disabled={disabled}
                      onClick={handleBrowseFolder}
                    >
                      <FolderPlus className="h-3.5 w-3.5" />
                      {t("workspace.addFolder")}
                    </Button>
                  </div>
                )}
              </div>

              {/* Queued Files List (Stitch divide-y clean rows, strict LTR paths) */}
              {items.length > 0 && (
                <div className="flex flex-col gap-2">
                  <div className="flex items-center justify-between px-0.5">
                    <span className="text-body-sm text-on-surface-variant tabular-nums">
                      {items.length === 1
                        ? t("workspace.queuedSingular")
                        : t("workspace.queuedPlural", { count: items.length })}
                    </span>
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={() => onChange(field.name, [])}
                      className="text-body-sm text-on-surface-variant transition-colors duration-state-change hover:text-error"
                    >
                      {t("workspace.clearAll")}
                    </button>
                  </div>

                  <ul
                    className="max-h-60 divide-y divide-outline-variant overflow-y-auto rounded border border-outline-variant bg-surface"
                    aria-label={fieldLabel}
                  >
                    {items.map((itemPath, idx) => {
                      const hasExt = /\.[a-z0-9]{2,6}$/i.test(itemPath);
                      return (
                        <li
                          key={`${itemPath}-${idx}`}
                          className="flex items-center justify-between gap-4 px-gutter-lg py-gutter-md"
                        >
                          <div className="flex min-w-0 flex-1 items-center gap-gutter-md">
                            {hasExt ? (
                              <FileText className="h-4 w-4 shrink-0 text-on-surface-variant" />
                            ) : (
                              <FolderOpen className="h-4 w-4 shrink-0 text-on-surface-variant" />
                            )}
                            <div className="flex min-w-0 flex-1 flex-col">
                              <span
                                dir="ltr"
                                className="truncate text-left text-body-md text-on-surface"
                              >
                                {getBaseName(itemPath)}
                              </span>
                              <span
                                dir="ltr"
                                className="truncate text-left font-mono text-body-sm text-on-surface-variant"
                                title={itemPath}
                              >
                                {itemPath}
                              </span>
                            </div>
                          </div>

                          <div className="flex shrink-0 items-center gap-1">
                            <button
                              type="button"
                              aria-label={t("workspace.moveUp")}
                              disabled={disabled || idx === 0}
                              onClick={() => moveItem(idx, -1)}
                              className="inline-flex h-7 w-7 items-center justify-center rounded text-on-surface-variant transition-colors duration-state-change hover:bg-surface-container-high hover:text-on-surface disabled:opacity-30"
                            >
                              <ArrowUp className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              aria-label={t("workspace.moveDown")}
                              disabled={disabled || idx === items.length - 1}
                              onClick={() => moveItem(idx, 1)}
                              className="inline-flex h-7 w-7 items-center justify-center rounded text-on-surface-variant transition-colors duration-state-change hover:bg-surface-container-high hover:text-on-surface disabled:opacity-30"
                            >
                              <ArrowDown className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              aria-label={t("workspace.removeItem")}
                              disabled={disabled}
                              onClick={() => removeItem(idx)}
                              className="inline-flex h-7 w-7 items-center justify-center rounded text-on-surface-variant transition-colors duration-state-change hover:bg-surface-container-high hover:text-error"
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              )}
            </div>
          );
        }

        if (field.type === "select") {
          const strVal =
            value === undefined || value === null ? "" : String(value);
          return (
            <div key={field.name} className="flex flex-col gap-1.5">
              <label
                htmlFor={`field-${field.name}`}
                className="text-label-lg text-on-surface"
              >
                {fieldLabel}
                {field.required && (
                  <span className="ms-1 text-on-surface-variant">*</span>
                )}
              </label>
              <select
                id={`field-${field.name}`}
                disabled={disabled}
                value={strVal}
                onChange={(e) => onChange(field.name, e.target.value)}
                className="flex h-9 w-full rounded border border-outline-variant bg-surface-container px-3 py-1.5 text-body-md text-on-surface transition-colors duration-state-change focus-visible:border-accent focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45"
              >
                {(field.options || []).map((opt) => (
                  <option
                    key={opt.value}
                    value={opt.value}
                    className="bg-surface-container text-on-surface"
                  >
                    {opt.label}
                  </option>
                ))}
              </select>
              {field.description && (
                <p className="text-body-sm text-on-surface-variant">
                  {field.description}
                </p>
              )}
            </div>
          );
        }

        if (field.type === "integer" || field.type === "number") {
          const strVal =
            value === undefined || value === null ? "" : String(value);
          const inspectedPages =
            field.name === "start_page" || field.name === "end_page"
              ? Object.values(pdfInfoMap).find(
                  (info) => info && info.page_count !== null
                )?.page_count
              : undefined;

          return (
            <div key={field.name} className="flex flex-col gap-1.5">
              <div className="flex items-center justify-between">
                <label
                  htmlFor={`field-${field.name}`}
                  className="text-label-lg text-on-surface"
                >
                  {fieldLabel}
                  {field.required && (
                    <span className="ms-1 text-on-surface-variant">*</span>
                  )}
                </label>
                {inspectedPages && (
                  <span className="font-mono text-body-sm text-on-surface-variant tabular-nums">
                    {t("workspace.maxPages", { count: inspectedPages })}
                  </span>
                )}
              </div>
              <Input
                id={`field-${field.name}`}
                dir="ltr"
                type="number"
                step={field.type === "integer" ? 1 : "any"}
                min={field.min_value ?? undefined}
                max={inspectedPages ?? field.max_value ?? undefined}
                disabled={disabled}
                value={strVal}
                placeholder={field.placeholder ?? undefined}
                className="text-left"
                onChange={(e) => {
                  const raw = e.target.value;
                  if (raw === "") {
                    onChange(field.name, "");
                  } else {
                    const num =
                      field.type === "integer"
                        ? parseInt(raw, 10)
                        : parseFloat(raw);
                    onChange(field.name, Number.isNaN(num) ? raw : num);
                  }
                }}
              />
              {field.description && (
                <p className="text-body-sm text-on-surface-variant">
                  {field.description}
                </p>
              )}
            </div>
          );
        }

        if (field.type === "boolean") {
          const checked = Boolean(value);
          return (
            <div
              key={field.name}
              className="flex items-center justify-between gap-4 border-t border-outline-variant py-gutter-sm"
            >
              <div className="flex flex-col gap-0.5">
                <label
                  htmlFor={`field-${field.name}`}
                  className="cursor-pointer text-label-lg text-on-surface"
                >
                  {fieldLabel}
                </label>
                {field.description && (
                  <p className="text-body-sm text-on-surface-variant">
                    {field.description}
                  </p>
                )}
              </div>
              <Switch
                id={`field-${field.name}`}
                checked={checked}
                disabled={disabled}
                onCheckedChange={(v) => onChange(field.name, v)}
              />
            </div>
          );
        }

        if (field.type === "color") {
          const hexVal = typeof value === "string" && value ? value : "#ffffff";
          return (
            <div key={field.name} className="flex flex-col gap-1.5">
              <label className="text-label-lg text-on-surface">
                {fieldLabel}
              </label>
              <div className="flex items-center gap-gutter-sm">
                <input
                  type="color"
                  disabled={disabled}
                  value={hexVal}
                  onChange={(e) => onChange(field.name, e.target.value)}
                  className="h-9 w-12 cursor-pointer rounded border border-outline-variant bg-surface-container p-1"
                />
                <Input
                  dir="ltr"
                  value={hexVal}
                  disabled={disabled}
                  onChange={(e) => onChange(field.name, e.target.value)}
                  className="w-36 text-left font-mono text-mono-sm"
                />
              </div>
            </div>
          );
        }

        if (field.type === "password") {
          const shown = Boolean(revealedPasswords[field.name]);
          return (
            <div key={field.name} className="flex flex-col gap-1.5">
              <label
                htmlFor={`field-${field.name}`}
                className="text-label-lg text-on-surface"
              >
                {fieldLabel}
                {field.required && (
                  <span className="ms-1 text-on-surface-variant">*</span>
                )}
              </label>
              <div className="relative">
                <Input
                  id={`field-${field.name}`}
                  type={shown ? "text" : "password"}
                  disabled={disabled}
                  value={typeof value === "string" ? value : ""}
                  placeholder={field.placeholder ?? undefined}
                  onChange={(e) => onChange(field.name, e.target.value)}
                  className="pe-9"
                />
                <button
                  type="button"
                  onClick={() =>
                    setRevealedPasswords((prev) => ({
                      ...prev,
                      [field.name]: !prev[field.name],
                    }))
                  }
                  className="absolute end-2.5 top-2.5 text-on-surface-variant hover:text-on-surface"
                  title={
                    shown
                      ? t("workspace.hidePassword")
                      : t("workspace.showPassword")
                  }
                >
                  {shown ? (
                    <EyeOff className="h-4 w-4" />
                  ) : (
                    <Eye className="h-4 w-4" />
                  )}
                </button>
              </div>
              {field.description && (
                <p className="text-body-sm text-on-surface-variant">
                  {field.description}
                </p>
              )}
            </div>
          );
        }

        if (field.type === "textarea") {
          return (
            <div key={field.name} className="flex flex-col gap-1.5">
              <label
                htmlFor={`field-${field.name}`}
                className="text-label-lg text-on-surface"
              >
                {fieldLabel}
                {field.required && (
                  <span className="ms-1 text-on-surface-variant">*</span>
                )}
              </label>
              <textarea
                id={`field-${field.name}`}
                dir="auto"
                rows={3}
                disabled={disabled}
                value={typeof value === "string" ? value : ""}
                placeholder={field.placeholder ?? undefined}
                onChange={(e) => onChange(field.name, e.target.value)}
                className="flex w-full rounded border border-outline-variant bg-surface-container px-3 py-2 text-body-md text-on-surface transition-colors duration-state-change placeholder:text-on-surface-variant focus-visible:border-accent focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45"
              />
              {field.description && (
                <p className="text-body-sm text-on-surface-variant">
                  {field.description}
                </p>
              )}
            </div>
          );
        }

        if (field.type === "save_file") {
          const pathStr = typeof value === "string" ? value : "";
          return (
            <div key={field.name} className="flex flex-col gap-1.5">
              <div className="flex items-center justify-between">
                <label className="text-label-lg text-on-surface">
                  {fieldLabel}
                </label>
                {pathStr && (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => onChange(field.name, "")}
                    className="text-body-sm text-on-surface-variant hover:text-on-surface"
                  >
                    {t("workspace.useDefault")}
                  </button>
                )}
              </div>
              <div className="flex gap-gutter-sm">
                <Input
                  dir="ltr"
                  value={pathStr}
                  disabled={disabled}
                  onChange={(e) => onChange(field.name, e.target.value)}
                  placeholder={t("workspace.outputPlaceholder")}
                  className="text-left font-mono text-mono-sm"
                />
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={disabled}
                  className="h-9 shrink-0"
                  onClick={async () => {
                    const picked = await pickSaveFile(
                      pathStr || defaultOutputPath,
                      field.accept,
                      `Choose ${field.label}`
                    );
                    if (picked) onChange(field.name, picked);
                  }}
                >
                  {t("workspace.browse")}
                </Button>
              </div>
              {field.description && (
                <p className="text-body-sm text-on-surface-variant">
                  {field.description}
                </p>
              )}
            </div>
          );
        }

        const isLtrTextField =
          LTR_TEXT_FIELD_NAMES.has(field.name) ||
          (field.name === "content" && toolId === "qr_generator");

        return (
          <div key={field.name} className="flex flex-col gap-1.5">
            <label
              htmlFor={`field-${field.name}`}
              className="text-label-lg text-on-surface"
            >
              {fieldLabel}
              {field.required && (
                <span className="ms-1 text-on-surface-variant">*</span>
              )}
            </label>
            <Input
              id={`field-${field.name}`}
              dir={isLtrTextField ? "ltr" : "auto"}
              disabled={disabled}
              value={typeof value === "string" ? value : ""}
              placeholder={field.placeholder ?? undefined}
              className={
                isLtrTextField ? "text-left font-mono text-mono-sm" : undefined
              }
              onChange={(e) => onChange(field.name, e.target.value)}
            />
            {field.description && (
              <p className="text-body-sm text-on-surface-variant">
                {field.description}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
};
