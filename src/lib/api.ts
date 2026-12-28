import type {
  HealthResponse,
  ImagePreviewResponse,
  JobLogEntry,
  JobProgress,
  JobSnapshot,
  PdfFormsResponse,
  PdfInfo,
  PdfThumbnailsResponse,
  PluginStatus,
  PreviewResult,
  ScreenCaptureResponse,
  SectionSpec,
  ToolMetadata,
  ToolResult,
} from "@/types/api";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const data = (await response.json()) as { detail?: string };
      if (data.detail) detail = data.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export function fetchHealth(baseUrl: string): Promise<HealthResponse> {
  return requestJson<HealthResponse>(`${baseUrl}/health`);
}

export function fetchSections(baseUrl: string): Promise<SectionSpec[]> {
  return requestJson<SectionSpec[]>(`${baseUrl}/api/sections`);
}

export function fetchTools(baseUrl: string): Promise<ToolMetadata[]> {
  return requestJson<ToolMetadata[]>(`${baseUrl}/api/tools`);
}

export function inspectPdf(baseUrl: string, path: string): Promise<PdfInfo> {
  return requestJson<PdfInfo>(`${baseUrl}/api/inspect/pdf`, {
    method: "POST",
    body: JSON.stringify({ path }),
  });
}

export function fetchPdfThumbnails(
  baseUrl: string,
  path: string,
  maxPages = 40,
  thumbWidth = 170,
  page?: number
): Promise<PdfThumbnailsResponse> {
  return requestJson<PdfThumbnailsResponse>(`${baseUrl}/api/inspect/pdf/thumbnails`, {
    method: "POST",
    body: JSON.stringify({
      path,
      max_pages: maxPages,
      thumb_width: thumbWidth,
      page: page ?? null,
    }),
  });
}

export function fetchPdfForms(
  baseUrl: string,
  path: string
): Promise<PdfFormsResponse> {
  return requestJson<PdfFormsResponse>(`${baseUrl}/api/inspect/pdf/forms`, {
    method: "POST",
    body: JSON.stringify({ path }),
  });
}

export function inspectImage(
  baseUrl: string,
  path: string,
  detectCard = false
): Promise<ImagePreviewResponse> {
  return requestJson<ImagePreviewResponse>(`${baseUrl}/api/inspect/image`, {
    method: "POST",
    body: JSON.stringify({ path, max_dim: 1200, detect_card: detectCard }),
  });
}

export function captureScreen(
  baseUrl: string,
  delaySeconds = 0
): Promise<ScreenCaptureResponse> {
  return requestJson<ScreenCaptureResponse>(`${baseUrl}/api/screen/capture`, {
    method: "POST",
    body: JSON.stringify({ delay_seconds: delaySeconds, monitor_index: 1 }),
  });
}

export function previewTool(
  baseUrl: string,
  toolId: string,
  params: Record<string, unknown>
): Promise<PreviewResult> {
  return requestJson<PreviewResult>(`${baseUrl}/api/tools/${toolId}/preview`, {
    method: "POST",
    body: JSON.stringify({ params }),
  });
}

export function runTool(
  baseUrl: string,
  toolId: string,
  params: Record<string, unknown>
): Promise<{ job_id: string }> {
  return requestJson<{ job_id: string }>(`${baseUrl}/api/tools/${toolId}/run`, {
    method: "POST",
    body: JSON.stringify({ params }),
  });
}

export function fetchJob(baseUrl: string, jobId: string): Promise<JobSnapshot> {
  return requestJson<JobSnapshot>(`${baseUrl}/api/jobs/${jobId}`);
}

export function fetchPlugins(baseUrl: string): Promise<PluginStatus[]> {
  return requestJson<PluginStatus[]>(`${baseUrl}/api/plugins`);
}

export function startPluginInstall(
  baseUrl: string,
  pluginId: string,
  modelSize?: string
): Promise<{ job_id: string }> {
  const qs = modelSize ? `?model_size=${encodeURIComponent(modelSize)}` : "";
  return requestJson<{ job_id: string }>(
    `${baseUrl}/api/plugins/${pluginId}/install${qs}`,
    { method: "POST" }
  );
}

export function uninstallPlugin(
  baseUrl: string,
  pluginId: string
): Promise<PluginStatus> {
  return requestJson<PluginStatus>(`${baseUrl}/api/plugins/${pluginId}`, {
    method: "DELETE",
  });
}

export interface JobEventHandlers {
  onStatus?: (status: string) => void;
  onLog?: (entry: JobLogEntry) => void;
  onProgress?: (progress: JobProgress) => void;
  onComplete?: (result: ToolResult) => void;
  onError?: (message: string) => void;
}

export function subscribeJobEvents(
  baseUrl: string,
  jobId: string,
  handlers: JobEventHandlers
): () => void {
  const source = new EventSource(`${baseUrl}/api/jobs/${jobId}/events`);
  let settled = false;

  source.addEventListener("status", (event) => {
    try {
      const data = JSON.parse((event as MessageEvent).data) as { status: string };
      handlers.onStatus?.(data.status);
    } catch {
      // ignore
    }
  });

  source.addEventListener("log", (event) => {
    try {
      const data = JSON.parse((event as MessageEvent).data) as JobLogEntry;
      handlers.onLog?.(data);
    } catch {
      // ignore
    }
  });

  source.addEventListener("progress", (event) => {
    try {
      const data = JSON.parse((event as MessageEvent).data) as JobProgress;
      handlers.onProgress?.(data);
    } catch {
      // ignore
    }
  });

  source.addEventListener("complete", (event) => {
    settled = true;
    try {
      const data = JSON.parse((event as MessageEvent).data) as {
        result: ToolResult;
      };
      handlers.onComplete?.(data.result);
    } finally {
      source.close();
    }
  });

  source.addEventListener("error", (event) => {
    if (event instanceof MessageEvent && typeof event.data === "string") {
      settled = true;
      try {
        const data = JSON.parse(event.data) as { error?: string };
        handlers.onError?.(data.error || "Job failed.");
      } catch {
        handlers.onError?.(event.data);
      }
      source.close();
      return;
    }

    if (!settled && source.readyState === EventSource.CLOSED) {
      handlers.onError?.("Lost connection to backend event stream.");
    }
  });

  return () => {
    settled = true;
    source.close();
  };
}
