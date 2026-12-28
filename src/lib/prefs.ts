import type { ToolInputField } from "@/types/api";

const FAVORITES_KEY = "pyhacks.favorites.v1";
const RECENTS_KEY = "pyhacks.recents.v1";
const TOOL_PREFS_KEY = "pyhacks.tool_prefs.v1";

function safeParse<T>(raw: string | null, fallback: T): T {
  if (!raw) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export function loadFavorites(): string[] {
  return safeParse<string[]>(localStorage.getItem(FAVORITES_KEY), []);
}

export function saveFavorites(ids: string[]): void {
  localStorage.setItem(FAVORITES_KEY, JSON.stringify(ids));
}

export function loadRecents(): string[] {
  return safeParse<string[]>(localStorage.getItem(RECENTS_KEY), []);
}

export function recordRecentTool(toolId: string, maxItems = 6): string[] {
  const prev = loadRecents().filter((id) => id !== toolId);
  const next = [toolId, ...prev].slice(0, maxItems);
  localStorage.setItem(RECENTS_KEY, JSON.stringify(next));
  return next;
}

export function clearRecents(): void {
  localStorage.removeItem(RECENTS_KEY);
}

const PERSISTABLE_TYPES = new Set([
  "select",
  "boolean",
  "integer",
  "number",
  "color",
]);

export function loadToolPrefs(toolId: string): Record<string, unknown> {
  const all = safeParse<Record<string, Record<string, unknown>>>(
    localStorage.getItem(TOOL_PREFS_KEY),
    {}
  );
  return all[toolId] || {};
}

export function saveToolPrefs(
  toolId: string,
  inputs: ToolInputField[],
  values: Record<string, unknown>
): void {
  const all = safeParse<Record<string, Record<string, unknown>>>(
    localStorage.getItem(TOOL_PREFS_KEY),
    {}
  );
  const subset: Record<string, unknown> = {};
  for (const field of inputs) {
    if (
      PERSISTABLE_TYPES.has(field.type) &&
      field.name !== "start_page" &&
      field.name !== "end_page"
    ) {
      if (values[field.name] !== undefined) {
        subset[field.name] = values[field.name];
      }
    }
  }
  all[toolId] = subset;
  localStorage.setItem(TOOL_PREFS_KEY, JSON.stringify(all));
}

export function clearAllToolPrefs(): void {
  localStorage.removeItem(TOOL_PREFS_KEY);
}
