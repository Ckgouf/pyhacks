import React from "react";
import { Contact2, Link2, QrCode, Wifi } from "lucide-react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useI18n } from "@/i18n";
import { cn } from "@/lib/utils";
import type { PreviewResult } from "@/types/api";

interface QrTabsProps {
  qrType: string;
  onSelectType: (type: string) => void;
  disabled?: boolean;
}

export const QrModeTabs: React.FC<QrTabsProps> = ({
  qrType,
  onSelectType,
  disabled = false,
}) => {
  const { t } = useI18n();
  const tabs = [
    { id: "url", label: t("panels.qrUrlText"), icon: Link2 },
    { id: "wifi", label: t("panels.qrWifi"), icon: Wifi },
    { id: "vcard", label: t("panels.qrVcard"), icon: Contact2 },
  ];

  return (
    <div className="grid grid-cols-3 gap-1 rounded border border-outline-variant bg-surface p-1">
      {tabs.map((tab) => {
        const Icon = tab.icon;
        const active = qrType === tab.id;
        return (
          <button
            key={tab.id}
            type="button"
            disabled={disabled}
            onClick={() => onSelectType(tab.id)}
            className={cn(
              "flex items-center justify-center gap-2 rounded px-3 py-1.5 text-label-sm transition-colors duration-state-change",
              active
                ? "bg-primary text-on-primary"
                : "text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface"
            )}
          >
            <Icon className="h-3.5 w-3.5" />
            {tab.label}
          </button>
        );
      })}
    </div>
  );
};

interface QrLivePreviewCardProps {
  preview: PreviewResult | null;
}

export const QrLivePreviewCard: React.FC<QrLivePreviewCardProps> = ({
  preview,
}) => {
  const { t } = useI18n();
  const dataUrl =
    typeof preview?.extra?.qr_data_url === "string"
      ? preview.extra.qr_data_url
      : null;
  const payload =
    typeof preview?.extra?.payload_text === "string"
      ? preview.extra.payload_text
      : "";

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2">
          <QrCode className="h-4 w-4 text-on-surface-variant" />
          {t("panels.qrPreviewTitle")}
        </CardTitle>
        <CardDescription>{t("panels.qrPreviewDesc")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex min-h-[210px] items-center justify-center rounded border border-outline-variant bg-surface p-4">
          {dataUrl ? (
            <img
              src={dataUrl}
              alt="Live QR Code Preview"
              className="h-48 w-48 rounded border border-outline-variant bg-white object-contain"
            />
          ) : (
            <p className="text-center text-body-sm text-on-surface-variant">
              {t("panels.qrEmpty")}
            </p>
          )}
        </div>
        {payload && (
          <div
            dir="ltr"
            className="rounded border border-outline-variant bg-surface p-2.5 text-left font-mono text-[11px] text-on-surface-variant whitespace-pre-wrap break-all"
          >
            {payload}
          </div>
        )}
      </CardContent>
    </Card>
  );
};
