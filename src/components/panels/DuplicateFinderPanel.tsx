import React from "react";
import { CopyCheck, ShieldCheck, Trash2 } from "lucide-react";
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

interface DuplicateFileEntry {
  path: string;
  filename: string;
  relative_path: string;
  modified_at: string;
  recommended_keep: boolean;
}

interface DuplicateGroup {
  hash: string;
  size_bytes: number;
  wasted_bytes: number;
  files: DuplicateFileEntry[];
}

interface DuplicateFinderPanelProps {
  preview: PreviewResult | null;
  selectedPaths: string[];
  onChangeSelectedPaths: (paths: string[]) => void;
  disabled?: boolean;
}

export const DuplicateFinderPanel: React.FC<DuplicateFinderPanelProps> = ({
  preview,
  selectedPaths,
  onChangeSelectedPaths,
  disabled = false,
}) => {
  const { t } = useI18n();
  const groups = Array.isArray(preview?.extra?.groups)
    ? (preview?.extra?.groups as DuplicateGroup[])
    : [];

  if (!preview || groups.length === 0) return null;

  const selectedSet = new Set(selectedPaths);

  const selectRecommendedCopies = () => {
    const recommended: string[] = [];
    for (const g of groups) {
      for (const f of g.files) {
        if (!f.recommended_keep) recommended.push(f.path);
      }
    }
    onChangeSelectedPaths(recommended);
  };

  const togglePath = (path: string) => {
    const next = new Set(selectedPaths);
    if (next.has(path)) next.delete(path);
    else next.add(path);
    onChangeSelectedPaths(Array.from(next));
  };

  let selectedBytes = 0;
  for (const g of groups) {
    for (const f of g.files) {
      if (selectedSet.has(f.path)) selectedBytes += g.size_bytes;
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <CopyCheck className="h-4 w-4 text-warning" />
              {t("panels.dupGroupsTitle", { count: groups.length })}
            </CardTitle>
            <CardDescription>
              {t("panels.dupGroupsDesc", {
                count: selectedPaths.length,
                size: formatBytes(selectedBytes),
              })}
            </CardDescription>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={disabled}
              className="h-7 px-2.5 text-xs"
              onClick={selectRecommendedCopies}
            >
              {t("panels.autoSelectCopies")}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={disabled}
              className="h-7 px-2 text-xs"
              onClick={() => onChangeSelectedPaths([])}
            >
              {t("workspace.clear")}
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent>
        <div className="max-h-80 space-y-3 overflow-y-auto pe-1">
          {groups.map((group) => {
            const allChecked = group.files.every((f) => selectedSet.has(f.path));
            return (
              <div
                key={group.hash}
                className="rounded border border-outline-variant bg-surface p-3 space-y-2"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-outline-variant/70 pb-2">
                  <div className="flex items-center gap-2">
                    <Badge dir="ltr" variant="secondary" className="font-mono text-[10px]">
                      SHA-256: {group.hash}...
                    </Badge>
                    <span className="text-body-sm text-on-surface-variant">
                      {t("panels.copiesMeta", {
                        size: formatBytes(group.size_bytes),
                        count: group.files.length,
                      })}
                    </span>
                  </div>
                  {allChecked && (
                    <Badge variant="destructive" className="text-[10px]">
                      {t("panels.allCopiesChecked")}
                    </Badge>
                  )}
                </div>

                <div className="space-y-1.5">
                  {group.files.map((file) => {
                    const checked = selectedSet.has(file.path);
                    return (
                      <label
                        key={file.path}
                        className={cn(
                          "flex cursor-pointer items-center gap-2.5 rounded border px-2.5 py-1.5 text-body-sm transition-colors",
                          checked
                            ? "border-warning/40 bg-warning/10"
                            : "border-transparent hover:bg-surface-container-high"
                        )}
                      >
                        <input
                          type="checkbox"
                          disabled={disabled}
                          checked={checked}
                          onChange={() => togglePath(file.path)}
                          className="h-3.5 w-3.5 accent-accent"
                        />
                        <div className="min-w-0 flex-1">
                          <div dir="ltr" className="truncate text-left font-mono text-[11px] text-on-surface">
                            {file.relative_path}
                          </div>
                          <div className="text-[10px] text-on-surface-variant">
                            {t("panels.modified", { date: file.modified_at })}
                          </div>
                        </div>
                        {file.recommended_keep && !checked ? (
                          <Badge variant="success" className="gap-1 text-[10px]">
                            <ShieldCheck className="h-2.5 w-2.5" />
                            {t("panels.keep")}
                          </Badge>
                        ) : checked ? (
                          <Badge variant="warning" className="gap-1 text-[10px]">
                            <Trash2 className="h-2.5 w-2.5" />
                            {t("panels.recycleBin")}
                          </Badge>
                        ) : null}
                      </label>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      </CardContent>
    </Card>
  );
};
