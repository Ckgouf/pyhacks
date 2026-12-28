import React from "react";
import { AlertTriangle, CheckSquare, Folder, File, Square } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useI18n } from "@/i18n";
import { cn, formatBytes } from "@/lib/utils";
import type { PreviewResult } from "@/types/api";

interface DryRunPreviewPanelProps {
  preview: PreviewResult | null;
  selectedIds: string[];
  onChangeSelectedIds: (ids: string[]) => void;
  disabled?: boolean;
}

export const DryRunPreviewPanel: React.FC<DryRunPreviewPanelProps> = ({
  preview,
  selectedIds,
  onChangeSelectedIds,
  disabled = false,
}) => {
  const { t } = useI18n();
  const extra = preview?.extra || {};
  const tableType = String(extra.table_type || "");
  const rows = Array.isArray(extra.rows)
    ? (extra.rows as Record<string, unknown>[])
    : [];

  if (!preview || rows.length === 0) return null;

  const selectedSet = new Set(selectedIds);
  const selectableIds = rows
    .filter((r) => (tableType === "rename" ? Boolean(r.changed) && !r.conflict : true))
    .map((r) => String(r.id));

  const toggleId = (id: string) => {
    const next = new Set(selectedIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    onChangeSelectedIds(Array.from(next));
  };

  const categoryCounts =
    tableType === "sort" && extra.category_counts
      ? (extra.category_counts as Record<string, number>)
      : null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="text-sm">
              {tableType === "rename"
                ? t("panels.renamePreviewTitle")
                : tableType === "sort"
                  ? t("panels.sortPreviewTitle")
                  : t("panels.junkPreviewTitle")}
            </CardTitle>
            <CardDescription>
              {t("panels.selectedCount", {
                selected: selectedIds.length,
                total: selectableIds.length,
              })}
            </CardDescription>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={disabled}
              className="h-7 px-2 text-xs"
              onClick={() => onChangeSelectedIds(selectableIds)}
            >
              <CheckSquare className="h-3 w-3" />
              {t("panels.selectAll")}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={disabled}
              className="h-7 px-2 text-xs"
              onClick={() => onChangeSelectedIds([])}
            >
              <Square className="h-3 w-3" />
              {t("panels.selectNone")}
            </Button>
          </div>
        </div>

        {categoryCounts && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {Object.entries(categoryCounts).map(([cat, count]) => (
              <Badge key={cat} variant="secondary">
                {cat}: {count}
              </Badge>
            ))}
          </div>
        )}
      </CardHeader>

      <CardContent>
        <div className="max-h-72 overflow-auto rounded border border-outline-variant bg-surface">
          <table className="w-full text-start text-body-sm">
            <thead className="sticky top-0 z-10 border-b border-outline-variant bg-surface-container text-[11px] uppercase tracking-wider text-on-surface-variant">
              {tableType === "rename" ? (
                <tr>
                  <th className="w-8 px-2.5 py-2"></th>
                  <th className="px-2.5 py-2 text-start">{t("panels.colBefore")}</th>
                  <th className="px-2.5 py-2 text-start">{t("panels.colAfter")}</th>
                  <th className="px-2.5 py-2 text-end">{t("panels.colStatus")}</th>
                </tr>
              ) : tableType === "sort" ? (
                <tr>
                  <th className="w-8 px-2.5 py-2"></th>
                  <th className="px-2.5 py-2 text-start">{t("panels.colFile")}</th>
                  <th className="px-2.5 py-2 text-start">{t("panels.colCategory")}</th>
                  <th className="px-2.5 py-2 text-start">{t("panels.colDestination")}</th>
                </tr>
              ) : (
                <tr>
                  <th className="w-8 px-2.5 py-2"></th>
                  <th className="px-2.5 py-2 text-start">{t("panels.colType")}</th>
                  <th className="px-2.5 py-2 text-start">{t("panels.colRelPath")}</th>
                  <th className="px-2.5 py-2 text-end">{t("panels.colSize")}</th>
                </tr>
              )}
            </thead>
            <tbody className="divide-y divide-border/60">
              {rows.map((row) => {
                const id = String(row.id);
                const checked = selectedSet.has(id);

                if (tableType === "rename") {
                  const changed = Boolean(row.changed);
                  const conflict = Boolean(row.conflict);
                  return (
                    <tr
                      key={id}
                      className={cn(
                        "transition-colors hover:bg-surface-container-high/50",
                        conflict && "bg-error/10",
                        !changed && "opacity-55"
                      )}
                    >
                      <td className="px-2.5 py-1.5">
                        <input
                          type="checkbox"
                          disabled={disabled || !changed || conflict}
                          checked={checked}
                          onChange={() => toggleId(id)}
                          className="h-3.5 w-3.5 accent-accent"
                        />
                      </td>
                      <td dir="ltr" className="max-w-[200px] truncate px-2.5 py-1.5 text-left font-mono text-[11px] text-on-surface-variant">
                        {String(row.before_name)}
                      </td>
                      <td dir="ltr" className="max-w-[220px] truncate px-2.5 py-1.5 text-left font-mono text-[11px] text-on-success-container">
                        {String(row.after_name)}
                      </td>
                      <td className="px-2.5 py-1.5 text-end">
                        {conflict ? (
                          <Badge variant="destructive" className="gap-1">
                            <AlertTriangle className="h-2.5 w-2.5" />
                            {t("panels.collision")}
                          </Badge>
                        ) : changed ? (
                          <Badge variant="default">{t("panels.rename")}</Badge>
                        ) : (
                          <Badge variant="outline">{t("panels.unchanged")}</Badge>
                        )}
                      </td>
                    </tr>
                  );
                }

                if (tableType === "sort") {
                  return (
                    <tr key={id} className="transition-colors hover:bg-surface-container-high/50">
                      <td className="px-2.5 py-1.5">
                        <input
                          type="checkbox"
                          disabled={disabled}
                          checked={checked}
                          onChange={() => toggleId(id)}
                          className="h-3.5 w-3.5 accent-accent"
                        />
                      </td>
                      <td dir="ltr" className="max-w-[190px] truncate px-2.5 py-1.5 text-left font-mono text-[11px] text-on-surface">
                        {String(row.filename)}
                      </td>
                      <td className="px-2.5 py-1.5">
                        <Badge variant="secondary">{String(row.category)}</Badge>
                      </td>
                      <td dir="ltr" className="max-w-[200px] truncate px-2.5 py-1.5 text-left font-mono text-[11px] text-on-success-container">
                        {String(row.after_name)}
                      </td>
                    </tr>
                  );
                }

                const isFolder = row.kind === "empty_folder";
                return (
                  <tr key={id} className="transition-colors hover:bg-surface-container-high/50">
                    <td className="px-2.5 py-1.5">
                      <input
                        type="checkbox"
                        disabled={disabled}
                        checked={checked}
                        onChange={() => toggleId(id)}
                        className="h-3.5 w-3.5 accent-accent"
                      />
                    </td>
                    <td className="px-2.5 py-1.5">
                      <Badge variant={isFolder ? "default" : "warning"} className="gap-1">
                        {isFolder ? (
                          <Folder className="h-2.5 w-2.5" />
                        ) : (
                          <File className="h-2.5 w-2.5" />
                        )}
                        {isFolder ? t("panels.emptyDir") : t("panels.junk")}
                      </Badge>
                    </td>
                    <td
                      dir="ltr"
                      className="max-w-[250px] truncate px-2.5 py-1.5 text-left font-mono text-[11px] text-on-surface"
                      title={String(row.reason || "")}
                    >
                      {String(row.relative_path)}
                    </td>
                    <td className="px-2.5 py-1.5 text-end font-mono text-[11px] text-on-surface-variant">
                      {isFolder ? "—" : formatBytes(Number(row.size_bytes || 0))}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
};
