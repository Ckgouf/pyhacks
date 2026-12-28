import React, { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Loader2, RefreshCw, Zap } from "lucide-react";
import { CommandPalette } from "@/components/CommandPalette";
import { SectionOverview } from "@/components/SectionOverview";
import { SettingsPluginsPage } from "@/components/SettingsPluginsPage";
import { Sidebar, type AppView } from "@/components/Sidebar";
import { ToolWorkspace } from "@/components/ToolWorkspace";
import { UserManualPage } from "@/components/UserManualPage";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n";
import { fetchHealth, fetchSections, fetchTools } from "@/lib/api";
import {
  loadFavorites,
  loadRecents,
  recordRecentTool,
  saveFavorites,
} from "@/lib/prefs";
import {
  getBackendInfo,
  onBackendStatus,
  restartBackend,
} from "@/lib/tauri";
import type {
  BackendInfo,
  HealthResponse,
  SectionSpec,
  ToolMetadata,
} from "@/types/api";

export const App: React.FC = () => {
  const { t } = useI18n();
  const [backendInfo, setBackendInfo] = useState<BackendInfo>({
    status: "starting",
    baseUrl: null,
    port: null,
    error: null,
    recentLogs: [],
  });
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [sections, setSections] = useState<SectionSpec[]>([]);
  const [tools, setTools] = useState<ToolMetadata[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [activeView, setActiveView] = useState<AppView>("section");
  const [activeSectionId, setActiveSectionId] =
    useState<string>("pdf_lifehacks");
  const [activeToolId, setActiveToolId] = useState<string | null>(null);
  const [paletteOpen, setPaletteOpen] = useState(false);

  const [favoriteIds, setFavoriteIds] = useState<string[]>(() =>
    loadFavorites()
  );
  const [recentIds, setRecentIds] = useState<string[]>(() => loadRecents());

  const loadCatalog = useCallback(async (baseUrl: string) => {
    setLoadError(null);
    try {
      const [healthData, sectionsData, toolsData] = await Promise.all([
        fetchHealth(baseUrl),
        fetchSections(baseUrl),
        fetchTools(baseUrl),
      ]);
      setHealth(healthData);
      setSections(sectionsData);
      setTools(toolsData);
      setActiveSectionId((prev) =>
        sectionsData.some((s) => s.id === prev)
          ? prev
          : sectionsData[0]?.id || "pdf_lifehacks"
      );
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Failed to load tool catalog."
      );
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    let unlisten: (() => void) | null = null;

    getBackendInfo().then((info) => {
      if (!mounted) return;
      setBackendInfo(info);
    });

    onBackendStatus((info) => {
      if (!mounted) return;
      setBackendInfo(info);
    }).then((fn) => {
      if (mounted) unlisten = fn;
      else fn();
    });

    return () => {
      mounted = false;
      unlisten?.();
    };
  }, []);

  useEffect(() => {
    if (backendInfo.status === "ready" && backendInfo.baseUrl) {
      loadCatalog(backendInfo.baseUrl);
    }
  }, [backendInfo.status, backendInfo.baseUrl, loadCatalog]);

  // Global Ctrl+K / Cmd+K shortcut for Command Palette
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const handleRestartBackend = async () => {
    setLoadError(null);
    const info = await restartBackend();
    setBackendInfo(info);
  };

  const handleToggleFavorite = (toolId: string) => {
    setFavoriteIds((prev) => {
      const next = prev.includes(toolId)
        ? prev.filter((id) => id !== toolId)
        : [toolId, ...prev];
      saveFavorites(next);
      return next;
    });
  };

  const activeSection =
    sections.find((s) => s.id === activeSectionId) || sections[0] || null;
  const activeTool = tools.find((t) => t.id === activeToolId) || null;

  const handleSelectHome = () => {
    setActiveToolId(null);
    setActiveView("home");
  };

  const handleSelectFavorites = () => {
    setActiveToolId(null);
    setActiveView("favorites");
  };

  const handleSelectSection = (sectionId: string) => {
    setActiveSectionId(sectionId);
    setActiveToolId(null);
    setActiveView("section");
  };

  const handleSelectTool = (tool: ToolMetadata) => {
    setActiveSectionId(tool.section);
    setActiveToolId(tool.id);
    setActiveView("tool");
    setRecentIds(recordRecentTool(tool.id));
  };

  const handleOpenSettings = () => {
    setActiveView("settings");
  };

  const handleOpenManual = () => {
    setActiveView("manual");
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-surface text-on-surface">
      <Sidebar
        sections={sections}
        favoriteCount={favoriteIds.length}
        activeView={activeView}
        activeSectionId={activeSectionId}
        onSelectHome={handleSelectHome}
        onSelectFavorites={handleSelectFavorites}
        onSelectSection={handleSelectSection}
        onOpenSettings={handleOpenSettings}
        onOpenManual={handleOpenManual}
        onOpenCommandPalette={() => setPaletteOpen(true)}
        backendInfo={backendInfo}
        onRestartBackend={handleRestartBackend}
      />

      <main className="flex-1 overflow-y-auto bg-surface">
        {backendInfo.status === "starting" ? (
          <div className="flex h-full flex-col items-center justify-center gap-4 p-8 text-center">
            <div className="flex h-11 w-11 items-center justify-center rounded-md border border-outline-variant bg-surface-container-high text-on-surface">
              <Zap className="h-5 w-5" />
            </div>
            <div className="space-y-1">
              <h2 className="text-headline-md text-on-surface">
                {t("app.startingTitle")}
              </h2>
              <p className="text-body-sm text-on-surface-variant">
                {t("app.startingSubtitle")}
              </p>
            </div>
            <Loader2 className="h-4 w-4 animate-spin text-on-surface-variant" />
          </div>
        ) : backendInfo.status === "error" || loadError ? (
          <div className="flex h-full flex-col items-center justify-center gap-4 p-8">
            <div className="w-full max-w-lg space-y-4 rounded-md border border-error/40 bg-surface-container p-6">
              <div className="flex items-start gap-3">
                <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-error" />
                <div className="space-y-1">
                  <h2 className="text-title-md text-on-surface">
                    {t("app.backendUnavailable")}
                  </h2>
                  <p className="text-body-sm text-on-surface-variant">
                    {backendInfo.error || loadError}
                  </p>
                </div>
              </div>

              {backendInfo.recentLogs.length > 0 && (
                <pre
                  dir="ltr"
                  className="max-h-44 overflow-y-auto whitespace-pre-wrap rounded border border-outline-variant bg-surface p-3 text-left font-mono text-mono-sm text-on-surface-variant"
                >
                  {backendInfo.recentLogs.join("\n")}
                </pre>
              )}

              <Button onClick={handleRestartBackend} size="sm">
                <RefreshCw className="h-3.5 w-3.5" />
                {t("app.retryBackend")}
              </Button>
            </div>
          </div>
        ) : activeView === "manual" ? (
          <UserManualPage
            sections={sections}
            tools={tools}
            onSelectTool={handleSelectTool}
          />
        ) : activeView === "settings" && backendInfo.baseUrl ? (
          <SettingsPluginsPage
            baseUrl={backendInfo.baseUrl}
            backendInfo={backendInfo}
            health={health}
            onPluginsChanged={() => {
              if (backendInfo.baseUrl) loadCatalog(backendInfo.baseUrl);
            }}
            onClearedRecents={() => setRecentIds([])}
          />
        ) : activeView === "tool" &&
          activeTool &&
          activeSection &&
          backendInfo.baseUrl ? (
          <ToolWorkspace
            baseUrl={backendInfo.baseUrl}
            section={activeSection}
            tool={activeTool}
            isFavorite={favoriteIds.includes(activeTool.id)}
            onToggleFavorite={handleToggleFavorite}
            onBack={() => {
              setActiveToolId(null);
              setActiveView("section");
            }}
            onPluginsChanged={() => {
              if (backendInfo.baseUrl) loadCatalog(backendInfo.baseUrl);
            }}
          />
        ) : activeView === "home" || activeView === "favorites" ? (
          <SectionOverview
            mode={activeView}
            sections={sections}
            allTools={tools}
            tools={tools}
            favoriteIds={favoriteIds}
            recentIds={recentIds}
            onToggleFavorite={handleToggleFavorite}
            onSelectTool={handleSelectTool}
            onSelectSection={handleSelectSection}
          />
        ) : activeSection ? (
          <SectionOverview
            mode="section"
            section={activeSection}
            sections={sections}
            allTools={tools}
            tools={tools.filter((t) => t.section === activeSection.id)}
            favoriteIds={favoriteIds}
            recentIds={recentIds}
            onToggleFavorite={handleToggleFavorite}
            onSelectTool={handleSelectTool}
            onSelectSection={handleSelectSection}
          />
        ) : (
          <div className="flex h-full items-center justify-center text-body-sm text-on-surface-variant">
            {t("app.loadingTools")}
          </div>
        )}
      </main>

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        tools={tools}
        sections={sections}
        favoriteIds={favoriteIds}
        onSelectTool={handleSelectTool}
      />
    </div>
  );
};

export default App;
