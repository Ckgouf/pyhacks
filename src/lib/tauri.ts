import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { open, save } from "@tauri-apps/plugin-dialog";
import type { BackendInfo } from "@/types/api";

export function isTauriRuntime(): boolean {
  return (
    typeof window !== "undefined" &&
    ("__TAURI_INTERNALS__" in window || "__TAURI__" in window)
  );
}

export async function getBackendInfo(): Promise<BackendInfo> {
  if (!isTauriRuntime()) {
    return {
      status: "ready",
      baseUrl: "http://127.0.0.1:8765",
      port: 8765,
      error: null,
      recentLogs: [],
    };
  }
  return invoke<BackendInfo>("get_backend_info");
}

export async function restartBackend(): Promise<BackendInfo> {
  if (!isTauriRuntime()) {
    return getBackendInfo();
  }
  return invoke<BackendInfo>("restart_backend");
}

export async function onBackendStatus(
  handler: (info: BackendInfo) => void
): Promise<UnlistenFn> {
  if (!isTauriRuntime()) {
    return () => {};
  }
  return listen<BackendInfo>("backend-status", (event) => {
    handler(event.payload);
  });
}

function buildFilters(accept?: string[] | null) {
  if (!accept || accept.length === 0) return undefined;
  const clean = accept.map((ext) => ext.replace(/^\./, "").toLowerCase());
  const label = clean.map((ext) => ext.toUpperCase()).join(", ");
  return [{ name: `${label} Files`, extensions: clean }];
}

export async function pickSingleFile(
  accept?: string[] | null,
  title = "Select File"
): Promise<string | null> {
  if (!isTauriRuntime()) return null;
  const result = await open({
    title,
    multiple: false,
    directory: false,
    filters: buildFilters(accept),
  });
  return typeof result === "string" ? result : null;
}

export async function pickMultipleFiles(
  accept?: string[] | null,
  title = "Select Files"
): Promise<string[]> {
  if (!isTauriRuntime()) return [];
  const result = await open({
    title,
    multiple: true,
    directory: false,
    filters: buildFilters(accept),
  });
  if (Array.isArray(result)) return result;
  if (typeof result === "string") return [result];
  return [];
}

export async function pickFolder(title = "Select Folder"): Promise<string | null> {
  if (!isTauriRuntime()) return null;
  const result = await open({
    title,
    multiple: false,
    directory: true,
  });
  return typeof result === "string" ? result : null;
}

export async function pickSaveFile(
  defaultPath?: string,
  accept?: string[] | null,
  title = "Choose Output Path"
): Promise<string | null> {
  if (!isTauriRuntime()) return null;
  const result = await save({
    title,
    defaultPath: defaultPath || undefined,
    filters: buildFilters(accept),
  });
  return typeof result === "string" ? result : null;
}

export async function subscribeDragDrop(callbacks: {
  onHover: (hovering: boolean, paths?: string[]) => void;
  onDrop: (paths: string[]) => void;
}): Promise<UnlistenFn> {
  if (!isTauriRuntime()) {
    return () => {};
  }
  return getCurrentWebview().onDragDropEvent((event) => {
    const payload = event.payload;
    if (payload.type === "enter" || payload.type === "over") {
      callbacks.onHover(true, "paths" in payload ? payload.paths : undefined);
    } else if (payload.type === "drop") {
      callbacks.onHover(false);
      if (payload.paths && payload.paths.length > 0) {
        callbacks.onDrop(payload.paths);
      }
    } else {
      callbacks.onHover(false);
    }
  });
}

export async function revealInExplorer(path: string): Promise<void> {
  if (!isTauriRuntime()) return;
  await invoke("reveal_in_explorer", { path });
}

export async function openPathInOs(path: string): Promise<void> {
  if (!isTauriRuntime()) return;
  await invoke("open_path", { path });
}
