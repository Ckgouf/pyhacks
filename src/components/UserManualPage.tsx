import React, { useMemo, useState } from "react";
import {
  BookOpen,
  Cpu,
  Keyboard,
  Search,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { useI18n } from "@/i18n";
import { cn } from "@/lib/utils";
import type { SectionSpec, ToolMetadata } from "@/types/api";

interface UserManualPageProps {
  sections: SectionSpec[];
  tools: ToolMetadata[];
  onSelectTool: (tool: ToolMetadata) => void;
}

const PLUGIN_ROWS = [
  {
    id: "ffmpeg",
    fallbackName: "FFmpeg",
    size: "~210 MB",
    location: "%APPDATA%\\PyHacks\\bin\\ffmpeg",
    toolIds: ["video_to_media", "video_toolkit"],
  },
  {
    id: "tesseract",
    fallbackName: "Tesseract OCR (English + Arabic)",
    size: "~65 MB",
    location: "%APPDATA%\\PyHacks\\bin\\tesseract",
    toolIds: ["pdf_ocr", "screen_region_ocr"],
  },
  {
    id: "libreoffice",
    fallbackName: "LibreOffice / MS Office COM",
    size: "~250 MB",
    location: "MS Office COM / %APPDATA%\\PyHacks\\bin\\libreoffice",
    toolIds: ["office_to_pdf"],
  },
  {
    id: "rembg_u2net",
    fallbackName: "Background Remover (u2net ONNX)",
    size: "~176 MB",
    location: "%APPDATA%\\PyHacks\\models\\u2net",
    toolIds: ["background_remover"],
  },
  {
    id: "whisper_models",
    fallbackName: "Offline Whisper (faster-whisper)",
    size: "465 MB – 1.6 GB",
    location: "%APPDATA%\\PyHacks\\models\\whisper",
    toolIds: ["offline_transcriber"],
  },
];

export const UserManualPage: React.FC<UserManualPageProps> = ({
  sections,
  tools,
  onSelectTool,
}) => {
  const { t, tSectionTitle, tToolTitle, tToolDesc, tPluginName } = useI18n();
  const [tableQuery, setTableQuery] = useState("");
  const [activeTab, setActiveTab] = useState<
    "all" | "getting-started" | "safety" | "plugins" | "reference"
  >("all");

  const normalized = tableQuery.trim().toLowerCase();

  const groupedTools = useMemo(() => {
    return sections
      .map((sec) => {
        const items = tools.filter((tool) => {
          if (tool.section !== sec.id) return false;
          if (!normalized) return true;
          const localTitle = tToolTitle(tool.id, tool.title).toLowerCase();
          const localDesc = tToolDesc(tool.id, tool.description).toLowerCase();
          const deps = tool.dependencies
            .map((d) => tPluginName(d.id, d.name))
            .join(" ")
            .toLowerCase();
          return (
            localTitle.includes(normalized) ||
            localDesc.includes(normalized) ||
            tool.title.toLowerCase().includes(normalized) ||
            deps.includes(normalized)
          );
        });
        return { section: sec, items };
      })
      .filter((g) => g.items.length > 0);
  }, [sections, tools, normalized, tToolTitle, tToolDesc, tPluginName]);

  const showSection = (
    id: "getting-started" | "safety" | "plugins" | "reference"
  ) => activeTab === "all" || activeTab === id;

  const toolCount = tools.length || 51;

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-section px-page-margin py-section">
      {/* Header */}
      <header className="flex flex-col gap-gutter-lg">
        <div className="flex flex-col gap-gutter-xs">
          <div className="flex items-center gap-2 text-on-surface-variant">
            <BookOpen className="h-4 w-4" />
            <span className="text-label-sm">{t("manual.badge")}</span>
          </div>
          <h1 className="text-headline-lg text-on-surface">
            {t("manual.title")}
          </h1>
          <p className="text-body-md text-on-surface-variant">
            {t("manual.subtitle", { count: toolCount })}
          </p>
        </div>

        {/* Quick Section Tabs */}
        <div className="flex flex-wrap items-center gap-gutter-sm" role="tablist">
          {(
            [
              { id: "all", label: t("manual.tabAll") },
              { id: "getting-started", label: t("manual.tabGettingStarted") },
              { id: "safety", label: t("manual.tabSafety") },
              { id: "plugins", label: t("manual.tabPlugins") },
              {
                id: "reference",
                label: t("manual.tabReference", { count: toolCount }),
              },
            ] as const
          ).map((tab) => {
            const selected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => setActiveTab(tab.id)}
                className={cn(
                  "rounded-full px-3 py-1 text-label-sm transition-colors duration-state-change",
                  selected
                    ? "bg-primary text-on-primary"
                    : "border border-outline-variant bg-surface-container text-on-surface-variant hover:border-outline hover:text-on-surface"
                )}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
      </header>

      {/* 1. Getting Started */}
      {showSection("getting-started") && (
        <section className="flex flex-col gap-gutter-md">
          <h2 className="flex items-center gap-2 text-title-md text-on-surface">
            <Sparkles className="h-4 w-4 text-on-surface-variant" />
            {t("manual.s1Title")}
          </h2>
          <div className="divide-y divide-outline-variant rounded-md border border-outline-variant bg-surface-container">
            <div className="flex flex-col gap-1 p-gutter-lg">
              <h3 className="text-label-lg text-on-surface">
                {t("manual.s1LaunchTitle")}
              </h3>
              <p className="text-body-sm text-on-surface-variant">
                {t("manual.s1LaunchBody")}
              </p>
            </div>
            <div className="flex flex-col gap-1 p-gutter-lg">
              <h3 className="text-label-lg text-on-surface">
                {t("manual.s1DropTitle")}
              </h3>
              <p className="text-body-sm text-on-surface-variant">
                {t("manual.s1DropBody")}
              </p>
            </div>
            <div className="flex flex-col gap-1 p-gutter-lg">
              <h3 className="flex items-center gap-1.5 text-label-lg text-on-surface">
                <Keyboard className="h-3.5 w-3.5 text-on-surface-variant" />
                {t("manual.s1SearchTitle")}
              </h3>
              <p className="text-body-sm text-on-surface-variant">
                {t("manual.s1SearchBody")}
              </p>
            </div>
          </div>
        </section>
      )}

      {/* 2. Safety Guarantees */}
      {showSection("safety") && (
        <section className="flex flex-col gap-gutter-md">
          <h2 className="flex items-center gap-2 text-title-md text-on-surface">
            <ShieldCheck className="h-4 w-4 text-on-surface-variant" />
            {t("manual.s2Title")}
          </h2>
          <ul className="divide-y divide-outline-variant border-y border-outline-variant">
            <li className="flex flex-col gap-1 py-gutter-md">
              <span className="text-label-lg text-on-surface">
                {t("manual.s2NonDestructiveTitle")}
              </span>
              <span className="text-body-sm text-on-surface-variant">
                {t("manual.s2NonDestructiveBody")}
              </span>
            </li>
            <li className="flex flex-col gap-1 py-gutter-md">
              <span className="text-label-lg text-on-surface">
                {t("manual.s2OverwriteTitle")}
              </span>
              <span className="text-body-sm text-on-surface-variant">
                {t("manual.s2OverwriteBody")}
              </span>
            </li>
            <li className="flex flex-col gap-1 py-gutter-md">
              <span className="text-label-lg text-on-surface">
                {t("manual.s2DryRunTitle")}
              </span>
              <span className="text-body-sm text-on-surface-variant">
                {t("manual.s2DryRunBody")}
              </span>
            </li>
            <li className="flex flex-col gap-1 py-gutter-md">
              <span className="text-label-lg text-on-surface">
                {t("manual.s2RecycleTitle")}
              </span>
              <span className="text-body-sm text-on-surface-variant">
                {t("manual.s2RecycleBody")}
              </span>
            </li>
          </ul>
        </section>
      )}

      {/* 3. On-Demand Plugins & AI Models */}
      {showSection("plugins") && (
        <section className="flex flex-col gap-gutter-md">
          <h2 className="flex items-center gap-2 text-title-md text-on-surface">
            <Cpu className="h-4 w-4 text-on-surface-variant" />
            {t("manual.s3Title")}
          </h2>
          <p className="text-body-sm text-on-surface-variant">
            {t("manual.s3Intro")}
          </p>

          <div className="overflow-x-auto rounded-md border border-outline-variant bg-surface-container">
            <table className="w-full text-start text-body-sm">
              <thead className="border-b border-outline-variant bg-surface text-[11px] uppercase tracking-wider text-on-surface-variant">
                <tr>
                  <th className="px-gutter-lg py-2.5 text-start font-medium">
                    {t("manual.colPlugin")}
                  </th>
                  <th className="px-gutter-lg py-2.5 text-start font-medium">
                    {t("manual.colSize")}
                  </th>
                  <th className="px-gutter-lg py-2.5 text-start font-medium">
                    {t("manual.colUsedBy")}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-outline-variant">
                {PLUGIN_ROWS.map((row) => (
                  <tr key={row.id}>
                    <td className="px-gutter-lg py-2.5 align-top">
                      <div className="font-medium text-on-surface">
                        {tPluginName(row.id, row.fallbackName)}
                      </div>
                      <div
                        dir="ltr"
                        className="mt-0.5 text-left font-mono text-[11px] text-on-surface-variant"
                      >
                        {row.location}
                      </div>
                    </td>
                    <td
                      dir="ltr"
                      className="whitespace-nowrap px-gutter-lg py-2.5 align-top text-left font-mono text-[11px] text-on-surface-variant"
                    >
                      {row.size}
                    </td>
                    <td className="px-gutter-lg py-2.5 align-top text-on-surface-variant">
                      {row.toolIds
                        .map((tid) => tToolTitle(tid, tid))
                        .join(" · ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* 4. Tool Reference (51 Tools) */}
      {showSection("reference") && (
        <section className="flex flex-col gap-gutter-lg">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-title-md text-on-surface">
              {t("manual.s4Title", { count: toolCount })}
            </h2>
            <div className="relative w-full sm:w-64">
              <Search className="pointer-events-none absolute start-2.5 top-2.5 h-3.5 w-3.5 text-on-surface-variant" />
              <Input
                value={tableQuery}
                onChange={(e) => setTableQuery(e.target.value)}
                placeholder={t("manual.filterPlaceholder")}
                className="h-8 ps-8 text-body-sm"
              />
            </div>
          </div>

          <div className="flex flex-col gap-gutter-xl">
            {groupedTools.map(({ section, items }) => (
              <div key={section.id} className="flex flex-col gap-gutter-sm">
                <h3 className="text-label-lg text-on-surface">
                  {tSectionTitle(section.id, section.title)}{" "}
                  <span className="font-mono text-body-sm text-on-surface-variant">
                    ({items.length})
                  </span>
                </h3>
                <div className="overflow-x-auto rounded-md border border-outline-variant bg-surface-container">
                  <table className="w-full text-start text-body-sm">
                    <thead className="border-b border-outline-variant bg-surface text-[11px] uppercase tracking-wider text-on-surface-variant">
                      <tr>
                        <th className="w-52 px-gutter-md py-2 text-start font-medium">
                          {t("manual.colTool")}
                        </th>
                        <th className="px-gutter-md py-2 text-start font-medium">
                          {t("manual.colWhatItDoes")}
                        </th>
                        <th className="w-40 px-gutter-md py-2 text-start font-medium">
                          {t("manual.colRequiredPlugin")}
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-outline-variant">
                      {items.map((tool) => {
                        const pluginNames = tool.dependencies
                          .map((d) => tPluginName(d.id, d.name))
                          .join(", ");
                        return (
                          <tr
                            key={tool.id}
                            onClick={() => onSelectTool(tool)}
                            className="cursor-pointer transition-colors duration-state-change hover:bg-surface-container-high"
                          >
                            <td className="px-gutter-md py-2 align-top font-medium text-on-surface">
                              {tToolTitle(tool.id, tool.title)}
                            </td>
                            <td className="px-gutter-md py-2 align-top text-on-surface-variant">
                              {tToolDesc(tool.id, tool.description)}
                            </td>
                            <td className="px-gutter-md py-2 align-top text-on-surface-variant">
                              {pluginNames || t("manual.none")}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};
