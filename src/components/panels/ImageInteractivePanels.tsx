import React, { useEffect, useRef, useState } from "react";
import {
  Camera,
  Check,
  Copy,
  CreditCard,
  Loader2,
  Scan,
  ShieldAlert,
  Trash2,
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
import { useI18n } from "@/i18n";
import { captureScreen, inspectImage } from "@/lib/api";
import type { ImagePreviewResponse } from "@/types/api";

/* -------------------------------------------------------------------------- */
/* 1. Interactive 4-Corner ID Card Perspective Warp Editor                    */
/* -------------------------------------------------------------------------- */

interface SingleCardWarpProps {
  title: string;
  baseUrl: string;
  imagePath: string;
  corners: number[][] | null;
  onChangeCorners: (c: number[][]) => void;
  disabled?: boolean;
}

const SingleCardWarp: React.FC<SingleCardWarpProps> = ({
  title,
  baseUrl,
  imagePath,
  corners,
  onChangeCorners,
  disabled = false,
}) => {
  const { t } = useI18n();
  const [imgData, setImgData] = useState<ImagePreviewResponse | null>(null);
  const [draggingCorner, setDraggingCorner] = useState<number | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!imagePath.trim()) {
      setImgData(null);
      return;
    }
    let cancelled = false;
    inspectImage(baseUrl, imagePath, true).then((res) => {
      if (cancelled) return;
      setImgData(res);
      if (res.detected_corners && res.detected_corners.length === 4) {
        onChangeCorners(res.detected_corners);
      }
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseUrl, imagePath]);

  if (!imagePath.trim() || !imgData?.data_url) return null;

  const activeCorners = corners ||
    imgData.detected_corners || [
      [0.08, 0.12],
      [0.92, 0.12],
      [0.92, 0.88],
      [0.08, 0.88],
    ];

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (draggingCorner === null || !containerRef.current || disabled) return;
    const rect = containerRef.current.getBoundingClientRect();
    const nx = Math.max(0.01, Math.min(0.99, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(0.01, Math.min(0.99, (e.clientY - rect.top) / rect.height));
    const next = activeCorners.map((pt, idx) =>
      idx === draggingCorner
        ? [Math.round(nx * 1000) / 1000, Math.round(ny * 1000) / 1000]
        : pt
    );
    onChangeCorners(next);
  };

  const pointsAttr = activeCorners
    .map(([x, y]) => `${x * 100},${y * 100}`)
    .join(" ");

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-xs">
        <span className="font-medium text-zinc-200">{title}</span>
        <span className="text-[11px] text-on-surface-variant">
          {t("panels.dragCornersHint")}
        </span>
      </div>
      <div
        ref={containerRef}
        onPointerMove={handlePointerMove}
        onPointerUp={() => setDraggingCorner(null)}
        onPointerLeave={() => setDraggingCorner(null)}
        className="relative mx-auto max-w-md select-none overflow-hidden rounded-lg border border-border bg-black"
      >
        <img
          src={imgData.data_url}
          alt={title}
          className="block w-full pointer-events-none"
          draggable={false}
        />
        <svg
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
          className="pointer-events-none absolute inset-0 h-full w-full"
        >
          <polygon
            points={pointsAttr}
            fill="rgba(16, 185, 129, 0.16)"
            stroke="#10b981"
            strokeWidth="0.7"
          />
        </svg>
        {activeCorners.map(([x, y], idx) => (
          <button
            key={idx}
            type="button"
            disabled={disabled}
            onPointerDown={(e) => {
              e.stopPropagation();
              setDraggingCorner(idx);
            }}
            style={{ left: `${x * 100}%`, top: `${y * 100}%` }}
            className="absolute -translate-x-1/2 -translate-y-1/2 h-5 w-5 cursor-grab rounded-full border-2 border-white bg-emerald-500 shadow-md active:cursor-grabbing"
            title={`Corner ${idx + 1}`}
          />
        ))}
      </div>
    </div>
  );
};

interface IdCardScannerPanelProps {
  baseUrl: string;
  frontPath: string;
  backPath: string;
  frontCorners: number[][] | null;
  backCorners: number[][] | null;
  onChangeFrontCorners: (c: number[][]) => void;
  onChangeBackCorners: (c: number[][]) => void;
  disabled?: boolean;
}

export const IdCardScannerPanel: React.FC<IdCardScannerPanelProps> = ({
  baseUrl,
  frontPath,
  backPath,
  frontCorners,
  backCorners,
  onChangeFrontCorners,
  onChangeBackCorners,
  disabled = false,
}) => {
  const { t } = useI18n();
  if (!frontPath.trim() && !backPath.trim()) return null;
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2">
          <CreditCard className="h-4 w-4 text-on-surface-variant" />
          {t("panels.idScannerTitle")}
        </CardTitle>
        <CardDescription>{t("panels.idScannerDesc")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <SingleCardWarp
          title={t("panels.frontSide")}
          baseUrl={baseUrl}
          imagePath={frontPath}
          corners={frontCorners}
          onChangeCorners={onChangeFrontCorners}
          disabled={disabled}
        />
        <SingleCardWarp
          title={t("panels.backSide")}
          baseUrl={baseUrl}
          imagePath={backPath}
          corners={backCorners}
          onChangeCorners={onChangeBackCorners}
          disabled={disabled}
        />
      </CardContent>
    </Card>
  );
};

/* -------------------------------------------------------------------------- */
/* 2. Interactive Drag-to-Select Image Blur / Pixelate Editor                 */
/* -------------------------------------------------------------------------- */

export interface ImageRegion {
  x_pct: number;
  y_pct: number;
  w_pct: number;
  h_pct: number;
}

interface ImageBlurPixelatePanelProps {
  baseUrl: string;
  imagePath: string;
  regions: ImageRegion[];
  onChangeRegions: (regions: ImageRegion[]) => void;
  disabled?: boolean;
}

export const ImageBlurPixelatePanel: React.FC<ImageBlurPixelatePanelProps> = ({
  baseUrl,
  imagePath,
  regions,
  onChangeRegions,
  disabled = false,
}) => {
  const { t } = useI18n();
  const [imgData, setImgData] = useState<ImagePreviewResponse | null>(null);
  const [draft, setDraft] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  const boxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!imagePath.trim()) {
      setImgData(null);
      return;
    }
    let cancelled = false;
    inspectImage(baseUrl, imagePath, false).then((res) => {
      if (!cancelled) setImgData(res);
    });
    return () => {
      cancelled = true;
    };
  }, [baseUrl, imagePath]);

  if (!imagePath.trim() || !imgData?.data_url) return null;

  const getRel = (e: React.MouseEvent) => {
    const rect = boxRef.current!.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100)),
      y: Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100)),
    };
  };

  return (
    <Card>
      <CardHeader className="pb-2">
        <div className="flex items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-warning" />
              {t("panels.blurRegionsTitle", { count: regions.length })}
            </CardTitle>
            <CardDescription>{t("panels.blurRegionsDesc")}</CardDescription>
          </div>
          {regions.length > 0 && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={disabled}
              onClick={() => onChangeRegions([])}
            >
              <Trash2 className="h-3.5 w-3.5" />
              {t("workspace.clearAll")}
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent>
        <div
          ref={boxRef}
          onMouseDown={(e) => {
            if (disabled) return;
            const pt = getRel(e);
            setDraft({ x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y });
          }}
          onMouseMove={(e) => {
            if (!draft) return;
            const pt = getRel(e);
            setDraft((prev) => (prev ? { ...prev, x1: pt.x, y1: pt.y } : null));
          }}
          onMouseUp={() => {
            if (!draft) return;
            const x_pct = Math.min(draft.x0, draft.x1);
            const y_pct = Math.min(draft.y0, draft.y1);
            const w_pct = Math.abs(draft.x1 - draft.x0);
            const h_pct = Math.abs(draft.y1 - draft.y0);
            if (w_pct > 0.8 && h_pct > 0.8) {
              onChangeRegions([
                ...regions,
                {
                  x_pct: Math.round(x_pct * 10) / 10,
                  y_pct: Math.round(y_pct * 10) / 10,
                  w_pct: Math.round(w_pct * 10) / 10,
                  h_pct: Math.round(h_pct * 10) / 10,
                },
              ]);
            }
            setDraft(null);
          }}
          className="relative mx-auto max-w-xl cursor-crosshair select-none overflow-hidden rounded-lg border border-border bg-black"
        >
          <img
            src={imgData.data_url}
            alt="Image Preview"
            className="block w-full pointer-events-none"
            draggable={false}
          />
          {regions.map((r, i) => (
            <div
              key={i}
              style={{
                left: `${r.x_pct}%`,
                top: `${r.y_pct}%`,
                width: `${r.w_pct}%`,
                height: `${r.h_pct}%`,
              }}
              className="absolute border-2 border-amber-400 bg-amber-400/25 backdrop-blur-sm"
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
              className="pointer-events-none absolute border-2 border-dashed border-accent bg-accent/20"
            />
          )}
        </div>
      </CardContent>
    </Card>
  );
};

/* -------------------------------------------------------------------------- */
/* 3. Screen-Region OCR Capture & Snipping Overlay                            */
/* -------------------------------------------------------------------------- */

interface ScreenRegionOcrPanelProps {
  baseUrl: string;
  captureId: string;
  region: ImageRegion | null;
  extractedText: string;
  onCaptured: (captureId: string, region: ImageRegion | null) => void;
  onChangeRegion: (region: ImageRegion) => void;
  disabled?: boolean;
}

export const ScreenRegionOcrPanel: React.FC<ScreenRegionOcrPanelProps> = ({
  baseUrl,
  region,
  extractedText,
  onCaptured,
  onChangeRegion,
  disabled = false,
}) => {
  const { t } = useI18n();
  const [capturing, setCapturing] = useState(false);
  const [shotUrl, setShotUrl] = useState<string | null>(null);
  const [captureErr, setCaptureErr] = useState<string | null>(null);
  const [draft, setDraft] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  const [copied, setCopied] = useState(false);
  const boxRef = useRef<HTMLDivElement | null>(null);

  const handleCapture = async (delaySec: number) => {
    setCapturing(true);
    setCaptureErr(null);
    try {
      const res = await captureScreen(baseUrl, delaySec);
      if (res.error) {
        setCaptureErr(res.error);
      } else {
        setShotUrl(res.data_url);
        onCaptured(res.capture_id, { x_pct: 10, y_pct: 10, w_pct: 80, h_pct: 80 });
      }
    } catch (err) {
      setCaptureErr(err instanceof Error ? err.message : String(err));
    } finally {
      setCapturing(false);
    }
  };

  const getRel = (e: React.MouseEvent) => {
    const rect = boxRef.current!.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100)),
      y: Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100)),
    };
  };

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Scan className="h-4 w-4 text-on-surface-variant" />
              {t("panels.screenOcrTitle")}
            </CardTitle>
            <CardDescription>{t("panels.screenOcrDesc")}</CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={disabled || capturing}
              onClick={() => handleCapture(0)}
            >
              {capturing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Camera className="h-3.5 w-3.5" />
              )}
              {t("panels.captureNow")}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={disabled || capturing}
              onClick={() => handleCapture(3)}
            >
              {t("panels.captureIn3s")}
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {captureErr && <p className="text-xs text-red-400">{captureErr}</p>}

        {shotUrl && (
          <div
            ref={boxRef}
            onMouseDown={(e) => {
              if (disabled) return;
              const pt = getRel(e);
              setDraft({ x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y });
            }}
            onMouseMove={(e) => {
              if (!draft) return;
              const pt = getRel(e);
              setDraft((prev) => (prev ? { ...prev, x1: pt.x, y1: pt.y } : null));
            }}
            onMouseUp={() => {
              if (!draft) return;
              const x_pct = Math.min(draft.x0, draft.x1);
              const y_pct = Math.min(draft.y0, draft.y1);
              const w_pct = Math.abs(draft.x1 - draft.x0);
              const h_pct = Math.abs(draft.y1 - draft.y0);
              if (w_pct > 1 && h_pct > 1) {
                onChangeRegion({
                  x_pct: Math.round(x_pct * 10) / 10,
                  y_pct: Math.round(y_pct * 10) / 10,
                  w_pct: Math.round(w_pct * 10) / 10,
                  h_pct: Math.round(h_pct * 10) / 10,
                });
              }
              setDraft(null);
            }}
            className="relative cursor-crosshair select-none overflow-hidden rounded-lg border border-border bg-black"
          >
            <img
              src={shotUrl}
              alt="Screen Capture"
              className="block w-full pointer-events-none"
              draggable={false}
            />
            {region && !draft && (
              <div
                style={{
                  left: `${region.x_pct}%`,
                  top: `${region.y_pct}%`,
                  width: `${region.w_pct}%`,
                  height: `${region.h_pct}%`,
                }}
                className="pointer-events-none absolute border-2 border-emerald-400 bg-emerald-400/15"
              />
            )}
            {draft && (
              <div
                style={{
                  left: `${Math.min(draft.x0, draft.x1)}%`,
                  top: `${Math.min(draft.y0, draft.y1)}%`,
                  width: `${Math.abs(draft.x1 - draft.x0)}%`,
                  height: `${Math.abs(draft.y1 - draft.y0)}%`,
                }}
                className="pointer-events-none absolute border-2 border-dashed border-accent bg-accent/20"
              />
            )}
          </div>
        )}

        {extractedText && (
          <div className="space-y-2 rounded-md border border-outline-variant bg-success-container p-3">
            <div className="flex items-center justify-between">
              <Badge variant="success">{t("panels.extractedOcrText")}</Badge>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={async () => {
                  await navigator.clipboard.writeText(extractedText);
                  setCopied(true);
                  window.setTimeout(() => setCopied(false), 1600);
                }}
              >
                {copied ? (
                  <>
                    <Check className="h-3 w-3 text-success" />
                    {t("panels.copiedBang")}
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3" />
                    {t("panels.copyToClipboard")}
                  </>
                )}
              </Button>
            </div>
            <pre
              dir="auto"
              className="max-h-48 overflow-auto whitespace-pre-wrap rounded border border-outline-variant bg-surface p-2.5 font-mono text-mono-sm text-on-surface"
            >
              {extractedText}
            </pre>
          </div>
        )}
      </CardContent>
    </Card>
  );
};
