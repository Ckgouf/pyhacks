import React, { useState } from "react";
import { ChevronRight, File, Folder, FolderOpen, HardDrive } from "lucide-react";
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
import { revealInExplorer } from "@/lib/tauri";
import { cn, formatBytes } from "@/lib/utils";
import type { ToolResult } from "@/types/api";

interface DiskNode {
  name: string;
  path: string;
  size_bytes: number;
  kind: "dir" | "file";
  file_count?: number;
  children?: DiskNode[];
}

export const DiskAnalyzerPanel: React.FC<{ result: ToolResult | null }> = ({
  result,
}) => {
  const { t } = useI18n();
  const [tab, setTab] = useState<"tree" | "largest">("tree");
  const [trail, setTrail] = useState<DiskNode[]>([]);

  const rootTree = result?.metrics?.tree as DiskNode | undefined;
  const largestFiles = Array.isArray(result?.metrics?.largest_files)
    ? (result?.metrics?.largest_files as {
        name: string;
        path: string;
        size_bytes: number;
      }[])
    : [];

  if (!rootTree) return null;

  const currentNode = trail.length > 0 ? trail[trail.length - 1] : rootTree;
  const parentSize = Math.max(currentNode.size_bytes, 1);
  const children = currentNode.children || [];

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <HardDrive className="h-4 w-4 text-on-surface-variant" />
              {t("panels.diskTitle")}
            </CardTitle>
            <CardDescription>
              {t("panels.diskDesc", { total: formatBytes(rootTree.size_bytes) })}
            </CardDescription>
          </div>
          <div className="flex gap-1 rounded border border-outline-variant bg-surface p-0.5 text-label-sm">
            <button
              type="button"
              onClick={() => setTab("tree")}
              className={cn(
                "rounded px-2.5 py-1 font-medium",
                tab === "tree" ? "bg-primary text-on-primary" : "text-on-surface-variant"
              )}
            >
              {t("panels.folderTree")}
            </button>
            <button
              type="button"
              onClick={() => setTab("largest")}
              className={cn(
                "rounded px-2.5 py-1 font-medium",
                tab === "largest" ? "bg-primary text-on-primary" : "text-on-surface-variant"
              )}
            >
              {t("panels.largestFiles", { count: largestFiles.length })}
            </button>
          </div>
        </div>

        {tab === "tree" && (
          <div className="mt-2 flex flex-wrap items-center gap-1 text-body-sm">
            <button
              type="button"
              onClick={() => setTrail([])}
              dir="ltr"
              className="font-medium text-accent hover:underline"
            >
              {rootTree.name}
            </button>
            {trail.map((node, idx) => (
              <React.Fragment key={node.path}>
                <ChevronRight className="h-3 w-3 text-on-surface-variant rtl:rotate-180" />
                <button
                  type="button"
                  dir="ltr"
                  onClick={() => setTrail(trail.slice(0, idx + 1))}
                  className="font-medium text-accent hover:underline"
                >
                  {node.name}
                </button>
              </React.Fragment>
            ))}
          </div>
        )}
      </CardHeader>

      <CardContent>
        {tab === "tree" ? (
          <div className="max-h-80 space-y-1.5 overflow-y-auto pe-1">
            {children.length === 0 ? (
              <p className="py-4 text-center text-body-sm text-on-surface-variant">
                {t("panels.noSubItems")}
              </p>
            ) : (
              children.map((child) => {
                const pct = Math.min(100, (child.size_bytes / parentSize) * 100);
                const isDir = child.kind === "dir";
                return (
                  <div
                    key={child.path}
                    className="rounded border border-outline-variant bg-surface p-2.5 space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        disabled={!isDir || !(child.children && child.children.length > 0)}
                        onClick={() => isDir && setTrail((prev) => [...prev, child])}
                        className="flex min-w-0 flex-1 items-center gap-2 text-start text-body-sm disabled:cursor-default"
                      >
                        {isDir ? (
                          <Folder className="h-4 w-4 shrink-0 text-on-surface-variant" />
                        ) : (
                          <File className="h-4 w-4 shrink-0 text-on-surface-variant" />
                        )}
                        <span dir="ltr" className="truncate text-left font-medium text-on-surface">
                          {child.name}
                        </span>
                        {isDir && typeof child.file_count === "number" && (
                          <Badge variant="outline" className="text-[10px]">
                            {t("panels.filesCount", { count: child.file_count })}
                          </Badge>
                        )}
                      </button>

                      <div className="flex items-center gap-2 shrink-0">
                        <span className="font-mono text-mono-sm text-on-surface tabular-nums">
                          {formatBytes(child.size_bytes)}
                        </span>
                        <span className="w-10 text-end font-mono text-[10px] text-on-surface-variant tabular-nums">
                          {pct.toFixed(1)}%
                        </span>
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          className="h-6 w-6"
                          title={t("workspace.showInExplorer")}
                          onClick={() => revealInExplorer(child.path)}
                        >
                          <FolderOpen className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-container-high">
                      <div
                        className={cn(
                          "h-full rounded-full",
                          isDir ? "bg-accent" : "bg-on-surface-variant"
                        )}
                        style={{ width: `${Math.max(1, pct)}%` }}
                      />
                    </div>
                  </div>
                );
              })
            )}
          </div>
        ) : (
          <div className="max-h-80 space-y-1.5 overflow-y-auto pe-1">
            {largestFiles.map((f) => (
              <div
                key={f.path}
                className="flex items-center justify-between gap-2 rounded border border-outline-variant bg-surface px-3 py-2 text-body-sm"
              >
                <div className="min-w-0 flex-1">
                  <div dir="ltr" className="truncate text-left font-medium text-on-surface">{f.name}</div>
                  <div dir="ltr" className="truncate text-left font-mono text-[10px] text-on-surface-variant" title={f.path}>
                    {f.path}
                  </div>
                </div>
                <span className="shrink-0 font-mono text-mono-sm text-on-surface tabular-nums">
                  {formatBytes(f.size_bytes)}
                </span>
                <Button
                  type="button"
                  size="icon"
                  variant="ghost"
                  className="h-6 w-6 shrink-0"
                  onClick={() => revealInExplorer(f.path)}
                >
                  <FolderOpen className="h-3.5 w-3.5" />
                </Button>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
};
