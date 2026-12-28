import React, { useEffect, useState } from "react";
import { Loader2, RotateCw, Trash2, Undo2 } from "lucide-react";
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
import { fetchPdfThumbnails } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { PdfPageThumbnail } from "@/types/api";

interface PdfPageEditorPanelProps {
  baseUrl: string;
  pdfPath: string;
  pageRotations: Record<string, number>;
  deletedPages: number[];
  onUpdateRotations: (next: Record<string, number>) => void;
  onUpdateDeletedPages: (next: number[]) => void;
  disabled?: boolean;
}

export const PdfPageEditorPanel: React.FC<PdfPageEditorPanelProps> = ({
  baseUrl,
  pdfPath,
  pageRotations,
  deletedPages,
  onUpdateRotations,
  onUpdateDeletedPages,
  disabled = false,
}) => {
  const { t } = useI18n();
  const [loading, setLoading] = useState(false);
  const [thumbnails, setThumbnails] = useState<PdfPageThumbnail[]>([]);
  const [totalPages, setTotalPages] = useState(0);
  const [truncated, setTruncated] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!pdfPath.trim()) {
      setThumbnails([]);
      setTotalPages(0);
      setError(null);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);
    fetchPdfThumbnails(baseUrl, pdfPath, 40)
      .then((res) => {
        if (cancelled) return;
        if (res.error) {
          setError(res.error);
          setThumbnails([]);
        } else {
          setThumbnails(res.thumbnails);
          setTotalPages(res.page_count);
          setTruncated(res.truncated);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [baseUrl, pdfPath]);

  if (!pdfPath.trim()) return null;

  const deletedSet = new Set(deletedPages);

  const handleRotatePage = (pageNum: number) => {
    const key = String(pageNum);
    const current = pageRotations[key] || 0;
    const nextAngle = (current + 90) % 360;
    const next = { ...pageRotations };
    if (nextAngle === 0) {
      delete next[key];
    } else {
      next[key] = nextAngle;
    }
    onUpdateRotations(next);
  };

  const handleToggleDelete = (pageNum: number) => {
    const next = new Set(deletedPages);
    if (next.has(pageNum)) {
      next.delete(pageNum);
    } else {
      next.add(pageNum);
    }
    onUpdateDeletedPages(Array.from(next).sort((a, b) => a - b));
  };

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between gap-2">
          <div>
            <CardTitle className="text-sm">{t("panels.pageEditorTitle")}</CardTitle>
            <CardDescription>
              {t("panels.pageEditorDesc")}
              {truncated ? ` (${thumbnails.length}/${totalPages})` : ""}
            </CardDescription>
          </div>
          {(Object.keys(pageRotations).length > 0 || deletedPages.length > 0) && (
            <Button
              size="sm"
              variant="ghost"
              disabled={disabled}
              onClick={() => {
                onUpdateRotations({});
                onUpdateDeletedPages([]);
              }}
            >
              <Undo2 className="h-3.5 w-3.5" />
              {t("panels.clearEdits")}
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="flex items-center gap-2 py-6 text-body-sm text-on-surface-variant">
            <Loader2 className="h-4 w-4 animate-spin text-on-surface-variant" />
            {t("panels.renderingThumbs")}
          </div>
        ) : error ? (
          <p className="text-body-sm text-error">{error}</p>
        ) : (
          <div className="grid max-h-[380px] grid-cols-2 gap-3 overflow-y-auto pe-1 sm:grid-cols-3 md:grid-cols-4">
            {thumbnails.map((thumb) => {
              const rot = pageRotations[String(thumb.page)] || 0;
              const isDeleted = deletedSet.has(thumb.page);

              return (
                <div
                  key={thumb.page}
                  className={cn(
                    "flex flex-col rounded border p-2 transition-colors",
                    isDeleted
                      ? "border-error/45 bg-error/10 opacity-65"
                      : rot > 0
                        ? "border-accent bg-accent-subtle/25"
                        : "border-outline-variant bg-surface"
                  )}
                >
                  <div className="mb-1.5 flex items-center justify-between">
                    <span className="font-mono text-[11px] font-medium text-on-surface">
                      p.{thumb.page}
                    </span>
                    {isDeleted ? (
                      <Badge variant="destructive" className="px-1.5 py-0 text-[9px]">
                        {t("panels.delete")}
                      </Badge>
                    ) : rot > 0 ? (
                      <Badge variant="default" className="px-1.5 py-0 text-[9px]">
                        +{rot}°
                      </Badge>
                    ) : null}
                  </div>

                  <div className="flex h-32 items-center justify-center overflow-hidden rounded bg-surface-container-high p-1">
                    <img
                      src={thumb.data_url}
                      alt={`Page ${thumb.page}`}
                      style={{ transform: `rotate(${rot}deg)` }}
                      className={cn(
                        "max-h-full max-w-full object-contain transition-transform duration-200",
                        isDeleted && "grayscale opacity-40"
                      )}
                    />
                  </div>

                  <div className="mt-2 flex items-center gap-1">
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      disabled={disabled || isDeleted}
                      onClick={() => handleRotatePage(thumb.page)}
                      className="h-7 flex-1 px-1.5 text-[11px]"
                      title="Rotate 90 deg clockwise"
                    >
                      <RotateCw className="h-3 w-3" />
                      90°
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant={isDeleted ? "outline" : "ghost"}
                      disabled={disabled}
                      onClick={() => handleToggleDelete(thumb.page)}
                      className={cn(
                        "h-7 px-2 text-[11px]",
                        isDeleted
                          ? "border-outline text-on-success-container"
                          : "text-on-surface-variant hover:text-error"
                      )}
                      title={isDeleted ? "Restore page" : "Mark page for deletion"}
                    >
                      {isDeleted ? (
                        <Undo2 className="h-3 w-3" />
                      ) : (
                        <Trash2 className="h-3 w-3" />
                      )}
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </CardContent>
    </Card>
  );
};
