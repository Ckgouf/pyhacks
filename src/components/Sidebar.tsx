import React from "react";
import {
  HelpCircle,
  Home,
  RefreshCw,
  Search,
  Settings,
  Star,
  Zap,
} from "lucide-react";
import { DynamicIcon } from "@/components/IconMap";
import { useI18n } from "@/i18n";
import { cn } from "@/lib/utils";
import type { BackendInfo, SectionSpec } from "@/types/api";

export type AppView =
  | "home"
  | "favorites"
  | "section"
  | "tool"
  | "settings"
  | "manual";

interface SidebarProps {
  sections: SectionSpec[];
  favoriteCount: number;
  activeView: AppView;
  activeSectionId: string;
  onSelectHome: () => void;
  onSelectFavorites: () => void;
  onSelectSection: (sectionId: string) => void;
  onOpenSettings: () => void;
  onOpenManual: () => void;
  onOpenCommandPalette: () => void;
  backendInfo: BackendInfo;
  onRestartBackend: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  sections,
  favoriteCount,
  activeView,
  activeSectionId,
  onSelectHome,
  onSelectFavorites,
  onSelectSection,
  onOpenSettings,
  onOpenManual,
  onOpenCommandPalette,
  backendInfo,
  onRestartBackend,
}) => {
  const { t, tSectionTitle } = useI18n();

  const statusDot =
    backendInfo.status === "ready"
      ? "bg-success"
      : backendInfo.status === "starting"
        ? "bg-warning animate-pulse"
        : "bg-error";

  const statusLabel =
    backendInfo.status === "ready"
      ? t("nav.ready")
      : backendInfo.status === "starting"
        ? t("nav.starting")
        : t("nav.engineError");

  return (
    <aside className="flex h-full w-[220px] shrink-0 select-none flex-col justify-between border-e border-outline-variant bg-surface p-gutter-md">
      <div className="flex flex-col gap-gutter-lg">
        {/* Minimal Monochrome Wordmark */}
        <button
          type="button"
          onClick={onSelectHome}
          className="flex items-center gap-gutter-sm rounded px-gutter-sm pt-gutter-xs text-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <span className="inline-flex h-6 w-6 items-center justify-center rounded-sm border border-outline-variant bg-surface-container-high text-on-surface">
            <Zap className="h-3.5 w-3.5" />
          </span>
          <span className="text-title-md text-on-surface">{t("app.name")}</span>
        </button>

        {/* Compact Search Trigger */}
        <button
          type="button"
          onClick={onOpenCommandPalette}
          className="flex w-full items-center justify-between gap-2 rounded border border-outline-variant bg-surface-container px-2.5 py-1.5 text-on-surface-variant transition-colors duration-state-change hover:border-outline hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          aria-label={t("nav.searchTrigger")}
        >
          <span className="flex min-w-0 items-center gap-2">
            <Search className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate text-body-sm">
              {t("nav.searchTrigger")}
            </span>
          </span>
          <span
            dir="ltr"
            className="shrink-0 font-mono text-[11px] text-on-surface-variant"
          >
            Ctrl+K
          </span>
        </button>

        {/* Flat Navigation List */}
        <nav className="flex flex-col gap-0.5" aria-label="Primary navigation">
          <button
            type="button"
            onClick={onSelectHome}
            aria-current={activeView === "home" ? "page" : undefined}
            className={cn(
              "flex w-full items-center gap-2.5 rounded px-2.5 py-1.5 text-start text-label-lg transition-colors duration-state-change",
              activeView === "home"
                ? "bg-surface-container-high text-on-surface"
                : "text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
            )}
          >
            <Home className="h-4 w-4 shrink-0" />
            <span className="truncate">{t("nav.home")}</span>
          </button>

          <button
            type="button"
            onClick={onSelectFavorites}
            aria-current={activeView === "favorites" ? "page" : undefined}
            className={cn(
              "flex w-full items-center gap-2.5 rounded px-2.5 py-1.5 text-start text-label-lg transition-colors duration-state-change",
              activeView === "favorites"
                ? "bg-surface-container-high text-on-surface"
                : "text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
            )}
          >
            <Star className="h-4 w-4 shrink-0" />
            <span className="flex-1 truncate">{t("nav.favorites")}</span>
            {favoriteCount > 0 && (
              <span className="font-mono text-[11px] text-on-surface-variant tabular-nums">
                {favoriteCount}
              </span>
            )}
          </button>

          <div
            className="my-gutter-sm border-t border-outline-variant"
            role="separator"
          />

          {sections.map((section) => {
            const isActive =
              (activeView === "section" || activeView === "tool") &&
              activeSectionId === section.id;
            const label = tSectionTitle(section.id, section.title);

            return (
              <button
                key={section.id}
                type="button"
                onClick={() => onSelectSection(section.id)}
                aria-current={isActive ? "page" : undefined}
                className={cn(
                  "flex w-full items-center gap-2.5 rounded px-2.5 py-1.5 text-start text-label-lg transition-colors duration-state-change",
                  isActive
                    ? "bg-surface-container-high text-on-surface"
                    : "text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
                )}
              >
                <DynamicIcon name={section.icon} className="h-4 w-4 shrink-0" />
                <span className="truncate">{label}</span>
              </button>
            );
          })}
        </nav>
      </div>

      {/* Sidebar Footer */}
      <div className="flex flex-col gap-gutter-sm border-t border-outline-variant pt-gutter-md">
        <button
          type="button"
          onClick={onOpenSettings}
          aria-current={activeView === "settings" ? "page" : undefined}
          className={cn(
            "flex w-full items-center gap-2.5 rounded px-2.5 py-1.5 text-start text-label-lg transition-colors duration-state-change",
            activeView === "settings"
              ? "bg-surface-container-high text-on-surface"
              : "text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
          )}
        >
          <Settings className="h-4 w-4 shrink-0" />
          <span className="truncate">{t("nav.settings")}</span>
        </button>

        <div className="flex items-center justify-between gap-2 px-2.5 py-1">
          <div className="flex min-w-0 items-center gap-2">
            <span
              className={cn("h-1.5 w-1.5 shrink-0 rounded-full", statusDot)}
              aria-hidden="true"
            />
            <span className="truncate text-body-sm text-on-surface-variant">
              {statusLabel}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-1">
            {backendInfo.status === "error" && (
              <button
                type="button"
                onClick={onRestartBackend}
                title={t("nav.restartBackend")}
                className="rounded p-1 text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface"
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </button>
            )}
            <button
              type="button"
              onClick={onOpenManual}
              aria-current={activeView === "manual" ? "page" : undefined}
              aria-label={t("nav.manual")}
              title={t("nav.manual")}
              className={cn(
                "inline-flex h-6 w-6 items-center justify-center rounded transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                activeView === "manual"
                  ? "bg-surface-container-high text-on-surface"
                  : "text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface"
              )}
            >
              <HelpCircle className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
};
