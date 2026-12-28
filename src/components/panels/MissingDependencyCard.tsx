import React, { useEffect, useRef, useState } from "react";
import { CheckCircle2, Download, Loader2, Package, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { useI18n } from "@/i18n";
import { startPluginInstall, subscribeJobEvents } from "@/lib/api";
import type { ExternalDependency, JobProgress } from "@/types/api";

interface MissingDependencyCardProps {
  baseUrl: string;
  dependencies: ExternalDependency[];
  onInstalled: () => void;
}

export const MissingDependencyCard: React.FC<MissingDependencyCardProps> = ({
  baseUrl,
  dependencies,
  onInstalled,
}) => {
  const { t, tPluginName } = useI18n();
  const missing = dependencies.filter((d) => !d.installed);
  const [installingId, setInstallingId] = useState<string | null>(null);
  const [progress, setProgress] = useState<JobProgress>({
    current: 0,
    total: 100,
    percent: 0,
    message: "",
  });
  const [error, setError] = useState<string | null>(null);
  const [doneMsg, setDoneMsg] = useState<string | null>(null);
  const cleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    return () => {
      cleanupRef.current?.();
    };
  }, []);

  if (missing.length === 0) return null;

  const handleInstall = async (dep: ExternalDependency) => {
    cleanupRef.current?.();
    setInstallingId(dep.id);
    setError(null);
    setDoneMsg(null);
    setProgress({
      current: 0,
      total: 100,
      percent: 2,
      message: `Starting ${dep.name} install...`,
    });

    try {
      const { job_id } = await startPluginInstall(baseUrl, dep.id);
      cleanupRef.current = subscribeJobEvents(baseUrl, job_id, {
        onProgress: (p) => setProgress(p),
        onComplete: (res) => {
          setDoneMsg(res.summary);
          setInstallingId(null);
          onInstalled();
        },
        onError: (msg) => {
          setError(msg);
          setInstallingId(null);
        },
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setInstallingId(null);
    }
  };

  return (
    <div className="space-y-3 rounded-md border border-outline bg-surface-container p-gutter-lg">
      {missing.map((dep) => {
        const isBusy = installingId === dep.id;
        const depName = tPluginName(dep.id, dep.name);
        return (
          <div key={dep.id} className="space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex items-start gap-3">
                <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded border border-outline-variant bg-surface-container-high text-on-surface">
                  <Package className="h-4 w-4" />
                </div>
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <h4 className="text-title-md text-on-surface">
                      {t("panels.pluginRequired", { name: depName })}
                    </h4>
                    <Badge variant="secondary">~{dep.approx_size_mb} MB</Badge>
                  </div>
                  <p className="text-body-sm text-on-surface-variant">
                    {t("panels.pluginInstallNote")}
                  </p>
                </div>
              </div>

              <Button
                size="sm"
                disabled={installingId !== null}
                onClick={() => handleInstall(dep)}
              >
                {isBusy ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    {t("settings.installing")}
                  </>
                ) : (
                  <>
                    <Download className="h-3.5 w-3.5" />
                    {t("panels.installPlugin", { name: depName })}
                  </>
                )}
              </Button>
            </div>

            {isBusy && (
              <div className="space-y-1.5">
                <Progress value={progress.percent} />
                <div className="flex justify-between text-body-sm text-on-surface-variant">
                  <span>{progress.message}</span>
                  <span className="font-mono tabular-nums">{Math.round(progress.percent)}%</span>
                </div>
              </div>
            )}
          </div>
        );
      })}

      {doneMsg && (
        <div className="flex items-center gap-2 text-body-sm text-on-success-container">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{doneMsg}</span>
        </div>
      )}

      {error && (
        <div className="flex items-start gap-2 text-body-sm text-error">
          <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
    </div>
  );
};
