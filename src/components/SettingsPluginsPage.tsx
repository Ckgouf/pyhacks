import React, { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle2, Loader2, RefreshCw, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { useI18n } from "@/i18n";
import {
  fetchPlugins,
  startPluginInstall,
  subscribeJobEvents,
  uninstallPlugin,
} from "@/lib/api";
import { clearAllToolPrefs, clearRecents } from "@/lib/prefs";
import { cn, formatBytes } from "@/lib/utils";
import type {
  BackendInfo,
  HealthResponse,
  JobProgress,
  PluginStatus,
} from "@/types/api";

interface SettingsPluginsPageProps {
  baseUrl: string;
  backendInfo: BackendInfo;
  health: HealthResponse | null;
  onPluginsChanged: () => void;
  onClearedRecents: () => void;
}

export const SettingsPluginsPage: React.FC<SettingsPluginsPageProps> = ({
  baseUrl,
  backendInfo,
  health,
  onPluginsChanged,
  onClearedRecents,
}) => {
  const { lang, setLang, t, tPluginName } = useI18n();
  const [plugins, setPlugins] = useState<PluginStatus[]>([]);
  const [loading, setLoading] = useState(true);
  const [installingId, setInstallingId] = useState<string | null>(null);
  const [uninstallingId, setUninstallingId] = useState<string | null>(null);
  const [whisperSize, setWhisperSize] = useState("small");
  const [installProgress, setInstallProgress] = useState<JobProgress>({
    current: 0,
    total: 100,
    percent: 0,
    message: "",
  });
  const [installLogs, setInstallLogs] = useState<string[]>([]);
  const [feedback, setFeedback] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);
  const cleanupRef = useRef<(() => void) | null>(null);

  const loadPlugins = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchPlugins(baseUrl);
      setPlugins(data);
    } catch (err) {
      setFeedback({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to load plugins.",
      });
    } finally {
      setLoading(false);
    }
  }, [baseUrl]);

  useEffect(() => {
    loadPlugins();
    return () => {
      cleanupRef.current?.();
    };
  }, [loadPlugins]);

  const handleInstall = async (plugin: PluginStatus) => {
    cleanupRef.current?.();
    setInstallingId(plugin.id);
    setFeedback(null);
    setInstallLogs([]);
    setInstallProgress({
      current: 0,
      total: 100,
      percent: 2,
      message: `${t("settings.installing")} ${tPluginName(plugin.id, plugin.name)}`,
    });

    try {
      const { job_id } = await startPluginInstall(
        baseUrl,
        plugin.id,
        plugin.id === "whisper_models" ? whisperSize : undefined
      );
      cleanupRef.current = subscribeJobEvents(baseUrl, job_id, {
        onProgress: (p) => setInstallProgress(p),
        onLog: (entry) =>
          setInstallLogs((prev) => [...prev.slice(-6), entry.message]),
        onComplete: async (res) => {
          setInstallingId(null);
          setFeedback({ type: "ok", text: res.summary });
          await loadPlugins();
          onPluginsChanged();
        },
        onError: (errMsg) => {
          setInstallingId(null);
          setFeedback({ type: "err", text: errMsg });
        },
      });
    } catch (err) {
      setInstallingId(null);
      setFeedback({
        type: "err",
        text: err instanceof Error ? err.message : String(err),
      });
    }
  };

  const handleUninstall = async (plugin: PluginStatus) => {
    setUninstallingId(plugin.id);
    setFeedback(null);
    try {
      await uninstallPlugin(baseUrl, plugin.id);
      setFeedback({
        type: "ok",
        text: t("settings.removedPluginMsg", {
          name: tPluginName(plugin.id, plugin.name),
        }),
      });
      await loadPlugins();
      onPluginsChanged();
    } catch (err) {
      setFeedback({
        type: "err",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setUninstallingId(null);
    }
  };

  const binaryPlugins = plugins.filter((p) => p.category !== "model");
  const modelPlugins = plugins.filter((p) => p.category === "model");

  const renderPluginRow = (plugin: PluginStatus) => {
    const isInstalling = installingId === plugin.id;
    const isUninstalling = uninstallingId === plugin.id;
    const pluginTitle = tPluginName(plugin.id, plugin.name);

    let statusText = t("settings.notInstalled");
    if (plugin.installed) {
      if (plugin.disk_usage_bytes > 0) {
        statusText = t("settings.installedSize", {
          size: formatBytes(plugin.disk_usage_bytes),
        });
      } else if (plugin.source === "office_com") {
        statusText = t("settings.installedOfficeCom");
      } else if (plugin.source === "path") {
        statusText = t("settings.installedPath");
      } else {
        statusText = t("settings.installed");
      }
    }

    const usedBySummary =
      plugin.used_by.length > 0
        ? t("settings.usedBy", { tools: plugin.used_by.join(", ") })
        : plugin.description;

    return (
      <li key={plugin.id} className="flex flex-col gap-3 py-gutter-lg">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <span className="text-title-md text-on-surface">{pluginTitle}</span>
            <span className="text-body-sm text-on-surface-variant">
              {usedBySummary}
            </span>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-gutter-md">
            <span className="text-body-sm text-on-surface-variant tabular-nums">
              {statusText}
            </span>

            {plugin.id === "whisper_models" && (
              <select
                aria-label="Whisper model size"
                value={whisperSize}
                onChange={(e) => setWhisperSize(e.target.value)}
                disabled={installingId !== null}
                className="rounded border border-outline-variant bg-surface-container px-2.5 py-1.5 text-label-sm text-on-surface transition-colors duration-state-change focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent"
              >
                <option value="small">{t("settings.whisperSmall")}</option>
                <option value="medium">{t("settings.whisperMedium")}</option>
                <option value="large-v3-turbo">
                  {t("settings.whisperLarge")}
                </option>
              </select>
            )}

            {(!plugin.installed ||
              plugin.source === "office_com" ||
              plugin.id === "whisper_models") && (
              <Button
                size="sm"
                variant="secondary"
                disabled={installingId !== null || isUninstalling}
                onClick={() => handleInstall(plugin)}
              >
                {isInstalling ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    {t("settings.installing")}
                  </>
                ) : plugin.installed && plugin.source === "office_com" ? (
                  t("settings.installPortable")
                ) : (
                  t("settings.install")
                )}
              </Button>
            )}

            {plugin.can_uninstall && (
              <Button
                size="sm"
                variant="secondary"
                disabled={installingId !== null || isUninstalling}
                onClick={() => handleUninstall(plugin)}
              >
                {isUninstalling ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  t("settings.remove")
                )}
              </Button>
            )}
          </div>
        </div>

        {isInstalling && (
          <div className="space-y-2 rounded border border-outline-variant bg-surface-container p-3">
            <Progress value={installProgress.percent} />
            <div className="flex items-center justify-between text-body-sm text-on-surface-variant">
              <span className="truncate">{installProgress.message}</span>
              <span className="font-mono tabular-nums">
                {Math.round(installProgress.percent)}%
              </span>
            </div>
            {installLogs.length > 0 && (
              <div
                dir="ltr"
                className="max-h-24 overflow-y-auto rounded border border-outline-variant bg-surface p-2 text-left font-mono text-[11px] text-on-surface-variant"
              >
                {installLogs.map((line, i) => (
                  <div key={i}>{line}</div>
                ))}
              </div>
            )}
          </div>
        )}
      </li>
    );
  };

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-section px-page-margin py-section">
      {/* Page Title */}
      <header className="flex items-start justify-between gap-4">
        <div className="flex flex-col gap-gutter-xs">
          <h1 className="text-headline-lg text-on-surface">
            {t("settings.title")}
          </h1>
          <p className="text-body-md text-on-surface-variant">
            {t("settings.subtitle")}
          </p>
        </div>

        <Button
          variant="ghost"
          size="sm"
          onClick={loadPlugins}
          disabled={loading}
        >
          <RefreshCw className={cn("h-3.5 w-3.5", loading && "animate-spin")} />
          {t("settings.rescan")}
        </Button>
      </header>

      {feedback && (
        <div
          className={cn(
            "flex items-center gap-2.5 rounded-md border px-gutter-lg py-gutter-md text-body-md",
            feedback.type === "ok"
              ? "border-outline-variant bg-success-container text-on-success-container"
              : "border-error/40 bg-error/10 text-error"
          )}
        >
          {feedback.type === "ok" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <XCircle className="h-4 w-4 shrink-0" />
          )}
          <span>{feedback.text}</span>
        </div>
      )}

      {/* Language Switcher */}
      <section className="flex flex-col gap-gutter-md" aria-labelledby="language-heading">
        <h2 id="language-heading" className="text-title-md text-on-surface">
          {t("settings.languageHeading")}
        </h2>
        <div className="flex flex-wrap items-center justify-between gap-4 border-y border-outline-variant py-gutter-lg">
          <div className="flex flex-col gap-1">
            <span className="text-title-md text-on-surface">
              {t("settings.languageLabel")}
            </span>
            <span className="text-body-sm text-on-surface-variant">
              {t("settings.languageDesc")}
            </span>
          </div>

          <div
            className="inline-flex rounded border border-outline-variant bg-surface-container p-0.5"
            role="group"
            aria-label={t("settings.languageLabel")}
          >
            <button
              type="button"
              onClick={() => setLang("en")}
              aria-pressed={lang === "en"}
              className={cn(
                "rounded-sm px-3 py-1 text-label-sm transition-colors duration-state-change",
                lang === "en"
                  ? "bg-primary text-on-primary"
                  : "text-on-surface-variant hover:text-on-surface"
              )}
            >
              English
            </button>
            <button
              type="button"
              onClick={() => setLang("ar")}
              aria-pressed={lang === "ar"}
              className={cn(
                "rounded-sm px-3 py-1 text-label-sm transition-colors duration-state-change",
                lang === "ar"
                  ? "bg-primary text-on-primary"
                  : "text-on-surface-variant hover:text-on-surface"
              )}
            >
              العربية
            </button>
          </div>
        </div>
      </section>

      {/* Section 1: Optional Engines */}
      <section className="flex flex-col gap-gutter-md" aria-labelledby="engines-heading">
        <h2 id="engines-heading" className="text-title-md text-on-surface">
          {t("settings.optionalEngines")}
        </h2>
        <ul className="divide-y divide-outline-variant border-y border-outline-variant">
          {binaryPlugins.map(renderPluginRow)}
        </ul>
      </section>

      {/* Section 2: Local AI Models */}
      <section className="flex flex-col gap-gutter-md" aria-labelledby="models-heading">
        <h2 id="models-heading" className="text-title-md text-on-surface">
          {t("settings.localAiModels")}
        </h2>
        <ul className="divide-y divide-outline-variant border-y border-outline-variant">
          {modelPlugins.map(renderPluginRow)}
        </ul>
      </section>

      {/* Section 3: Engine & Storage */}
      <section className="flex flex-col gap-gutter-md" aria-labelledby="engine-heading">
        <h2 id="engine-heading" className="text-title-md text-on-surface">
          {t("settings.engineStorage")}
        </h2>
        <div className="flex flex-wrap items-center justify-between gap-4 border-y border-outline-variant py-gutter-md">
          <div className="flex items-center gap-gutter-sm">
            <span
              className={cn(
                "h-1.5 w-1.5 shrink-0 rounded-full",
                backendInfo.status === "ready" ? "bg-success" : "bg-warning"
              )}
              aria-hidden="true"
            />
            <span
              dir="ltr"
              className="text-left font-mono text-mono-sm text-on-surface-variant tabular-nums"
            >
              {backendInfo.port
                ? `127.0.0.1:${backendInfo.port}`
                : "127.0.0.1"}
              {health?.python ? ` · Python ${health.python}` : ""}
            </span>
          </div>

          <div className="flex items-center gap-gutter-lg">
            <button
              type="button"
              onClick={() => {
                clearRecents();
                onClearedRecents();
                setFeedback({
                  type: "ok",
                  text: t("settings.clearedRecentMsg"),
                });
              }}
              className="text-label-sm text-on-surface-variant underline underline-offset-4 transition-colors duration-state-change hover:text-on-surface"
            >
              {t("settings.clearRecent")}
            </button>
            <button
              type="button"
              onClick={() => {
                clearAllToolPrefs();
                setFeedback({
                  type: "ok",
                  text: t("settings.resetPrefsMsg"),
                });
              }}
              className="text-label-sm text-on-surface-variant underline underline-offset-4 transition-colors duration-state-change hover:text-on-surface"
            >
              {t("settings.resetPrefs")}
            </button>
          </div>
        </div>
      </section>
    </div>
  );
};
