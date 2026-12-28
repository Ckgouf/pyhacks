import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import arDict from "./ar.json";
import enDict from "./en.json";

export type Language = "en" | "ar";

const LANG_STORAGE_KEY = "pyhacks_lang";

type Dict = Record<string, unknown>;

const DICTIONARIES: Record<Language, Dict> = {
  en: enDict as Dict,
  ar: arDict as Dict,
};

function resolvePath(dict: Dict, path: string): unknown {
  const parts = path.split(".");
  let current: unknown = dict;
  for (const part of parts) {
    if (
      current &&
      typeof current === "object" &&
      part in (current as Record<string, unknown>)
    ) {
      current = (current as Record<string, unknown>)[part];
    } else {
      return undefined;
    }
  }
  return current;
}

function interpolate(
  template: string,
  vars?: Record<string, string | number>
): string {
  if (!vars) return template;
  return template.replace(/\{\{(\w+)\}\}/g, (_, k) =>
    vars[k] !== undefined ? String(vars[k]) : `{{${k}}}`
  );
}

function loadSavedLanguage(): Language {
  try {
    const saved = localStorage.getItem(LANG_STORAGE_KEY);
    if (saved === "ar" || saved === "en") return saved;
  } catch {
    // ignore storage failures
  }
  return "en";
}

interface I18nContextValue {
  lang: Language;
  isRtl: boolean;
  setLang: (lang: Language) => void;
  t: (key: string, vars?: Record<string, string | number>) => string;
  tSectionTitle: (sectionId: string, fallback: string) => string;
  tSectionDesc: (sectionId: string, fallback: string) => string;
  tToolTitle: (toolId: string, fallback: string) => string;
  tToolDesc: (toolId: string, fallback: string) => string;
  tFieldLabel: (toolId: string, fieldName: string, fallback: string) => string;
  tPluginName: (pluginId: string, fallback: string) => string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export const I18nProvider: React.FC<{ children: React.ReactNode }> = ({
  children,
}) => {
  const [lang, setLangState] = useState<Language>(() => loadSavedLanguage());

  const setLang = useCallback((next: Language) => {
    setLangState(next);
    try {
      localStorage.setItem(LANG_STORAGE_KEY, next);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    const html = document.documentElement;
    html.dir = lang === "ar" ? "rtl" : "ltr";
    html.lang = lang;
  }, [lang]);

  const t = useCallback(
    (key: string, vars?: Record<string, string | number>): string => {
      const val =
        resolvePath(DICTIONARIES[lang], key) ??
        resolvePath(DICTIONARIES.en, key);
      if (typeof val === "string") {
        return interpolate(val, vars);
      }
      return key;
    },
    [lang]
  );

  const tSectionTitle = useCallback(
    (sectionId: string, fallback: string): string => {
      const val = resolvePath(DICTIONARIES[lang], `sections.${sectionId}.title`);
      return typeof val === "string" ? val : fallback;
    },
    [lang]
  );

  const tSectionDesc = useCallback(
    (sectionId: string, fallback: string): string => {
      const val = resolvePath(
        DICTIONARIES[lang],
        `sections.${sectionId}.description`
      );
      return typeof val === "string" ? val : fallback;
    },
    [lang]
  );

  const tToolTitle = useCallback(
    (toolId: string, fallback: string): string => {
      const val = resolvePath(DICTIONARIES[lang], `tools.${toolId}.title`);
      return typeof val === "string" ? val : fallback;
    },
    [lang]
  );

  const tToolDesc = useCallback(
    (toolId: string, fallback: string): string => {
      const val = resolvePath(DICTIONARIES[lang], `tools.${toolId}.description`);
      return typeof val === "string" ? val : fallback;
    },
    [lang]
  );

  const tFieldLabel = useCallback(
    (toolId: string, fieldName: string, fallback: string): string => {
      if (lang === "en") return fallback;
      const toolFields = (DICTIONARIES[lang].toolFields || {}) as Record<
        string,
        string
      >;
      const specific = toolFields[`${toolId}.${fieldName}`];
      if (typeof specific === "string") return specific;
      const fields = (DICTIONARIES[lang].fields || {}) as Record<
        string,
        string
      >;
      const generic = fields[fieldName];
      return typeof generic === "string" ? generic : fallback;
    },
    [lang]
  );

  const tPluginName = useCallback(
    (pluginId: string, fallback: string): string => {
      const val = resolvePath(DICTIONARIES[lang], `plugins.${pluginId}`);
      return typeof val === "string" ? val : fallback;
    },
    [lang]
  );

  const value = useMemo<I18nContextValue>(
    () => ({
      lang,
      isRtl: lang === "ar",
      setLang,
      t,
      tSectionTitle,
      tSectionDesc,
      tToolTitle,
      tToolDesc,
      tFieldLabel,
      tPluginName,
    }),
    [
      lang,
      setLang,
      t,
      tSectionTitle,
      tSectionDesc,
      tToolTitle,
      tToolDesc,
      tFieldLabel,
      tPluginName,
    ]
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
};

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    throw new Error("useI18n must be used within an I18nProvider");
  }
  return ctx;
}
