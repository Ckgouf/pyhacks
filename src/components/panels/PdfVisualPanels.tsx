import React, { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpDown,
  EyeOff,
  Loader2,
  PenTool,
  Trash2,
  Undo2,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useI18n } from "@/i18n";
import { fetchPdfForms, fetchPdfThumbnails } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { PdfFormFieldInfo, PdfPageThumbnail, ToolResult } from "@/types/api";

/* -------------------------------------------------------------------------- */
/* 1. Drag-and-Drop PDF Page Reorder Panel                                    */
/* -------------------------------------------------------------------------- */

interface PdfPageReorderPanelProps {
  baseUrl: string;
  pdfPath: string;
  pageOrder: number[];
  onChangeOrder: (order: number[]) => void;
  disabled?: boolean;
}

export const PdfPageReorderPanel: React.FC<PdfPageReorderPanelProps> = ({
  baseUrl,
  pdfPath,
  pageOrder,
  onChangeOrder,
  disabled = false,
}) => {
  const { t } = useI18n();
  const [thumbs, setThumbs] = useState<PdfPageThumbnail[]>([]);
  const [loading, setLoading] = useState(false);
  const [dragIdx, setDragIdx] = useState<number | null>(null);

  useEffect(() => {
    if (!pdfPath.trim()) {
      setThumbs([]);
      return;
    }
    let cancelled = false;
    setLoading(true);
    fetchPdfThumbnails(baseUrl, pdfPath, 40, 150)
      .then((res) => {
        if (cancelled) return;
        setThumbs(res.thumbnails || []);
        if (res.thumbnails.length > 0) {
          onChangeOrder(res.thumbnails.map((t) => t.page));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseUrl, pdfPath]);

  if (!pdfPath.trim()) return null;

  const thumbMap = new Map(thumbs.map((t) => [t.page, t]));
  const activeOrder = pageOrder.length > 0 ? pageOrder : thumbs.map((t) => t.page);

  const move = (from: number, to: number) => {
    if (to < 0 || to >= activeOrder.length || from === to) return;
    const next = [...activeOrder];
    const [item] = next.splice(from, 1);
    next.splice(to, 0, item);
    onChangeOrder(next);
  };

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <ArrowUpDown className="h-4 w-4 text-on-surface-variant" />
              {t("panels.reorderTitle")}
            </CardTitle>
            <CardDescription>{t("panels.reorderDesc")}</CardDescription>
          </div>
          <div className="flex gap-1.5">
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={disabled || activeOrder.length < 2}
              onClick={() => onChangeOrder([...activeOrder].reverse())}
            >
              {t("panels.reverseOrder")}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={disabled}
              onClick={() => onChangeOrder(thumbs.map((tItem) => tItem.page))}
            >
              <Undo2 className="h-3.5 w-3.5" />
              {t("workspace.reset")}
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="flex items-center gap-2 py-4 text-body-sm text-on-surface-variant">
            <Loader2 className="h-4 w-4 animate-spin text-on-surface-variant" />
            {t("panels.loadingThumbs")}
          </div>
        ) : (
          <div className="grid max-h-[340px] grid-cols-2 gap-2.5 overflow-y-auto pe-1 sm:grid-cols-3 md:grid-cols-4">
            {activeOrder.map((pageNum, idx) => {
              const t = thumbMap.get(pageNum);
              return (
                <div
                  key={`${pageNum}-${idx}`}
                  draggable={!disabled}
                  onDragStart={() => setDragIdx(idx)}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={() => {
                    if (dragIdx !== null) move(dragIdx, idx);
                    setDragIdx(null);
                  }}
                  className={cn(
                    "cursor-grab rounded border border-outline-variant bg-surface p-2 transition-colors hover:border-outline",
                    dragIdx === idx && "border-accent opacity-60"
                  )}
                >
                  <div className="mb-1 flex items-center justify-between text-[10px] font-mono">
                    <span className="text-muted-foreground">Pos #{idx + 1}</span>
                    <Badge variant="default" className="px-1.5 py-0 text-[9px]">
                      Orig p.{pageNum}
                    </Badge>
                  </div>
                  {t && (
                    <img
                      src={t.data_url}
                      alt={`Page ${pageNum}`}
                      className="mx-auto h-28 object-contain rounded bg-zinc-950"
                    />
                  )}
                  <div className="mt-1.5 flex justify-between gap-1">
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      className="h-6 w-6"
                      disabled={disabled || idx === 0}
                      onClick={() => move(idx, idx - 1)}
                    >
                      <ArrowLeft className="h-3 w-3" />
                    </Button>
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      className="h-6 w-6"
                      disabled={disabled || idx === activeOrder.length - 1}
                      onClick={() => move(idx, idx + 1)}
                    >
                      <ArrowRight className="h-3 w-3" />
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

/* -------------------------------------------------------------------------- */
/* 2. Click-to-Place PDF Page Preview (Add Text & Signature Placement)        */
/* -------------------------------------------------------------------------- */

interface PdfClickPlacementCardProps {
  baseUrl: string;
  pdfPath: string;
  pageNumber: number;
  xPct: number;
  yPct: number;
  label: string;
  onPlace: (xPct: number, yPct: number) => void;
}

export const PdfClickPlacementCard: React.FC<PdfClickPlacementCardProps> = ({
  baseUrl,
  pdfPath,
  pageNumber,
  xPct,
  yPct,
  label,
  onPlace,
}) => {
  const { t } = useI18n();
  const [thumb, setThumb] = useState<PdfPageThumbnail | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!pdfPath.trim()) {
      setThumb(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    fetchPdfThumbnails(baseUrl, pdfPath, 1, 680, Math.max(1, pageNumber))
      .then((res) => {
        if (!cancelled) setThumb(res.thumbnails[0] || null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [baseUrl, pdfPath, pageNumber]);

  if (!pdfPath.trim()) return null;

  const handleClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const rx = ((e.clientX - rect.left) / rect.width) * 100;
    const ry = ((e.clientY - rect.top) / rect.height) * 100;
    onPlace(
      Math.round(Math.max(0, Math.min(95, rx)) * 10) / 10,
      Math.round(Math.max(0, Math.min(95, ry)) * 10) / 10
    );
  };

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm">
          {t("panels.placementTitle", { page: pageNumber })}
        </CardTitle>
        <CardDescription>
          {t("panels.placementDesc", { label, x: xPct, y: yPct })}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="flex items-center gap-2 py-6 text-body-sm text-on-surface-variant">
            <Loader2 className="h-4 w-4 animate-spin text-on-surface-variant" />
            {t("panels.renderingPage", { page: pageNumber })}
          </div>
        ) : thumb ? (
          <div
            onClick={handleClick}
            className="relative mx-auto max-w-md cursor-crosshair overflow-hidden rounded border border-outline-variant bg-white"
          >
            <img
              src={thumb.data_url}
              alt={`Page ${pageNumber}`}
              className="block w-full select-none"
              draggable={false}
            />
            <div
              style={{ left: `${xPct}%`, top: `${yPct}%` }}
              className="pointer-events-none absolute -translate-x-1 -translate-y-1 rounded border-2 border-accent bg-accent/20 px-1.5 py-0.5 text-[10px] font-semibold text-black"
            >
              {label}
            </div>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
};

/* -------------------------------------------------------------------------- */
/* 3. Interactive AcroForm Filler + Signature Placement Panel                 */
/* -------------------------------------------------------------------------- */

interface PdfFormSignPanelProps {
  baseUrl: string;
  pdfPath: string;
  fieldValues: Record<string, unknown>;
  onChangeFieldValues: (next: Record<string, unknown>) => void;
  sigPage: number;
  sigX: number;
  sigY: number;
  hasSignature: boolean;
  onPlaceSignature: (x: number, y: number) => void;
  disabled?: boolean;
}

export const PdfFormSignPanel: React.FC<PdfFormSignPanelProps> = ({
  baseUrl,
  pdfPath,
  fieldValues,
  onChangeFieldValues,
  sigPage,
  sigX,
  sigY,
  hasSignature,
  onPlaceSignature,
  disabled = false,
}) => {
  const { t } = useI18n();
  const [fields, setFields] = useState<PdfFormFieldInfo[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!pdfPath.trim()) {
      setFields([]);
      return;
    }
    let cancelled = false;
    setLoading(true);
    fetchPdfForms(baseUrl, pdfPath)
      .then((res) => {
        if (cancelled) return;
        setFields(res.fields || []);
        const initial: Record<string, unknown> = {};
        for (const f of res.fields || []) {
          initial[f.name] = f.value;
        }
        if (res.fields.length > 0) onChangeFieldValues(initial);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseUrl, pdfPath]);

  if (!pdfPath.trim()) return null;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2">
            <PenTool className="h-4 w-4 text-on-surface-variant" />
            {t("panels.formsTitle", { count: fields.length })}
          </CardTitle>
          <CardDescription>
            {fields.length > 0
              ? t("panels.formsDescFound")
              : t("panels.formsDescEmpty")}
          </CardDescription>
        </CardHeader>
        {loading ? (
          <CardContent className="flex items-center gap-2 text-body-sm text-on-surface-variant">
            <Loader2 className="h-4 w-4 animate-spin" />
            {t("panels.inspectingForms")}
          </CardContent>
        ) : fields.length > 0 ? (
          <CardContent className="max-h-64 space-y-3 overflow-y-auto">
            {fields.map((f) => (
              <div key={f.name} className="space-y-1">
                <label className="flex items-center justify-between text-xs font-medium text-zinc-200">
                  <span>{f.label}</span>
                  <span className="font-mono text-[10px] text-muted-foreground">
                    p.{f.page}
                  </span>
                </label>
                {f.field_type === "checkbox" ? (
                  <label className="flex items-center gap-2 text-xs text-zinc-300">
                    <input
                      type="checkbox"
                      disabled={disabled}
                      checked={Boolean(fieldValues[f.name])}
                      onChange={(e) =>
                        onChangeFieldValues({
                          ...fieldValues,
                          [f.name]: e.target.checked,
                        })
                      }
                      className="h-4 w-4 accent-accent"
                    />
                    Checked
                  </label>
                ) : (
                  <Input
                    disabled={disabled}
                    value={String(fieldValues[f.name] ?? "")}
                    onChange={(e) =>
                      onChangeFieldValues({
                        ...fieldValues,
                        [f.name]: e.target.value,
                      })
                    }
                  />
                )}
              </div>
            ))}
          </CardContent>
        ) : null}
      </Card>

      {hasSignature && (
        <PdfClickPlacementCard
          baseUrl={baseUrl}
          pdfPath={pdfPath}
          pageNumber={sigPage}
          xPct={sigX}
          yPct={sigY}
          label="Signature"
          onPlace={onPlaceSignature}
        />
      )}
    </div>
  );
};

/* -------------------------------------------------------------------------- */
/* 4. Interactive Drag-to-Draw True PDF Redactor Panel                        */
/* -------------------------------------------------------------------------- */

export interface RedactBox {
  page: number;
  x_pct: number;
  y_pct: number;
  w_pct: number;
  h_pct: number;
}

interface PdfVisualRedactorPanelProps {
  baseUrl: string;
  pdfPath: string;
  boxes: RedactBox[];
  onChangeBoxes: (boxes: RedactBox[]) => void;
  disabled?: boolean;
}

export const PdfVisualRedactorPanel: React.FC<PdfVisualRedactorPanelProps> = ({
  baseUrl,
  pdfPath,
  boxes,
  onChangeBoxes,
  disabled = false,
}) => {
  const { t } = useI18n();
  const [pageNum, setPageNum] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [thumb, setThumb] = useState<PdfPageThumbnail | null>(null);
  const [draft, setDraft] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  const boxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setPageNum(1);
  }, [pdfPath]);

  useEffect(() => {
    if (!pdfPath.trim()) {
      setThumb(null);
      return;
    }
    let cancelled = false;
    fetchPdfThumbnails(baseUrl, pdfPath, 1, 680, pageNum).then((res) => {
      if (cancelled) return;
      setTotalPages(res.page_count || 1);
      setThumb(res.thumbnails[0] || null);
    });
    return () => {
      cancelled = true;
    };
  }, [baseUrl, pdfPath, pageNum]);

  if (!pdfPath.trim() || !thumb) return null;

  const getRelPct = (e: React.MouseEvent) => {
    const rect = boxRef.current!.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100)),
      y: Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100)),
    };
  };

  const pageBoxes = boxes.filter((b) => b.page === pageNum);

  return (
    <Card>
      <CardHeader className="pb-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <EyeOff className="h-4 w-4 text-error" />
              {t("panels.redactTitle", { page: pageNum, total: totalPages })}
            </CardTitle>
            <CardDescription>
              {t("panels.redactDesc", { count: boxes.length })}
            </CardDescription>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={pageNum <= 1}
              onClick={() => setPageNum((p) => Math.max(1, p - 1))}
            >
              {t("panels.prev")}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={pageNum >= totalPages}
              onClick={() => setPageNum((p) => Math.min(totalPages, p + 1))}
            >
              {t("panels.next")}
            </Button>
            {boxes.length > 0 && (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={disabled}
                onClick={() => onChangeBoxes([])}
              >
                <Trash2 className="h-3.5 w-3.5" />
                {t("workspace.clear")}
              </Button>
            )}
          </div>
        </div>
      </CardHeader>
      <CardContent>
        <div
          ref={boxRef}
          onMouseDown={(e) => {
            if (disabled) return;
            const pt = getRelPct(e);
            setDraft({ x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y });
          }}
          onMouseMove={(e) => {
            if (!draft) return;
            const pt = getRelPct(e);
            setDraft((prev) => (prev ? { ...prev, x1: pt.x, y1: pt.y } : null));
          }}
          onMouseUp={() => {
            if (!draft) return;
            const x_pct = Math.min(draft.x0, draft.x1);
            const y_pct = Math.min(draft.y0, draft.y1);
            const w_pct = Math.abs(draft.x1 - draft.x0);
            const h_pct = Math.abs(draft.y1 - draft.y0);
            if (w_pct > 1 && h_pct > 0.8) {
              onChangeBoxes([
                ...boxes,
                {
                  page: pageNum,
                  x_pct: Math.round(x_pct * 10) / 10,
                  y_pct: Math.round(y_pct * 10) / 10,
                  w_pct: Math.round(w_pct * 10) / 10,
                  h_pct: Math.round(h_pct * 10) / 10,
                },
              ]);
            }
            setDraft(null);
          }}
          className="relative mx-auto max-w-md cursor-crosshair select-none overflow-hidden rounded-lg border border-border bg-white shadow"
        >
          <img
            src={thumb.data_url}
            alt={`Page ${pageNum}`}
            className="block w-full pointer-events-none"
            draggable={false}
          />
          {pageBoxes.map((b, i) => (
            <div
              key={i}
              style={{
                left: `${b.x_pct}%`,
                top: `${b.y_pct}%`,
                width: `${b.w_pct}%`,
                height: `${b.h_pct}%`,
              }}
              className="absolute border border-red-500 bg-black/80"
            />
          ))}
          {draft && (
            <div
              style={{
                left: `${Math.min(draft.x0, draft.x1)}%`,
                top: `${Math.min(draft.y0, draft.y1)}%`,
                width: `${Math.abs(draft.x1 - draft.x0)}%`,
                height: `${Math.abs(draft.y1 - draft.y0)}%`,
              }}
              className="pointer-events-none absolute border-2 border-dashed border-red-500 bg-red-500/25"
            />
          )}
        </div>
      </CardContent>
    </Card>
  );
};

/* -------------------------------------------------------------------------- */
/* 5. PDF Compare Visual & Text Diff Result Panel                             */
/* -------------------------------------------------------------------------- */

export const PdfCompareResultPanel: React.FC<{ result: ToolResult | null }> = ({
  result,
}) => {
  const { t } = useI18n();
  if (!result) return null;
  const textDiff =
    typeof result.metrics?.text_diff === "string" ? result.metrics.text_diff : "";
  const visualDiffs = Array.isArray(result.metrics?.visual_diffs)
    ? (result.metrics.visual_diffs as {
        page: number;
        changed_percent: number;
        data_url: string;
      }[])
    : [];

  if (!textDiff && visualDiffs.length === 0) return null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-sm">{t("panels.compareTitle")}</CardTitle>
        <CardDescription>{t("panels.compareDesc")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {visualDiffs.length > 0 && (
          <div className="space-y-3">
            {visualDiffs.map((v) => (
              <div key={v.page} className="space-y-1.5">
                <div className="flex items-center justify-between text-body-sm">
                  <span className="font-medium text-on-surface">
                    #{v.page}
                  </span>
                  <Badge variant={v.changed_percent > 0 ? "warning" : "success"}>
                    {v.changed_percent > 0
                      ? t("panels.pixelsChanged", { percent: v.changed_percent })
                      : t("panels.identical")}
                  </Badge>
                </div>
                <img
                  src={v.data_url}
                  alt={`Visual Diff Page ${v.page}`}
                  className="w-full rounded border border-outline-variant"
                />
              </div>
            ))}
          </div>
        )}

        {textDiff && (
          <div
            dir="ltr"
            className="max-h-60 overflow-auto rounded border border-outline-variant bg-surface p-3 text-left font-mono text-mono-sm leading-relaxed"
          >
            {textDiff.split("\n").map((line, i) => (
              <div
                key={i}
                className={cn(
                  line.startsWith("+") && !line.startsWith("+++")
                    ? "text-on-success-container"
                    : line.startsWith("-") && !line.startsWith("---")
                      ? "text-error"
                      : line.startsWith("@@")
                        ? "text-accent"
                        : "text-on-surface-variant"
                )}
              >
                {line || " "}
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
};
