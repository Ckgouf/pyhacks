import React, { useEffect, useMemo, useRef, useState } from "react";
import { Search, Star, X } from "lucide-react";
import { DynamicIcon } from "@/components/IconMap";
import { useI18n } from "@/i18n";
import { cn } from "@/lib/utils";
import type { SectionSpec, ToolMetadata } from "@/types/api";

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  tools: ToolMetadata[];
  sections: SectionSpec[];
  favoriteIds: string[];
  onSelectTool: (tool: ToolMetadata) => void;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  open,
  onClose,
  tools,
  sections,
  favoriteIds,
  onSelectTool,
}) => {
  const { t, tSectionTitle, tToolTitle, tToolDesc } = useI18n();
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const favSet = useMemo(() => new Set(favoriteIds), [favoriteIds]);
  const sectionMap = useMemo(
    () =>
      new Map(sections.map((s) => [s.id, tSectionTitle(s.id, s.title)])),
    [sections, tSectionTitle]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return tools;
    return tools.filter((tool) => {
      const localTitle = tToolTitle(tool.id, tool.title).toLowerCase();
      const localDesc = tToolDesc(tool.id, tool.description).toLowerCase();
      const secName = (sectionMap.get(tool.section) || tool.section).toLowerCase();
      return (
        localTitle.includes(q) ||
        localDesc.includes(q) ||
        tool.title.toLowerCase().includes(q) ||
        tool.description.toLowerCase().includes(q) ||
        secName.includes(q)
      );
    });
  }, [query, tools, sectionMap, tToolTitle, tToolDesc]);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveIndex(0);
      window.setTimeout(() => inputRef.current?.focus(), 10);
    }
  }, [open]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIndex((i) =>
          filtered.length > 0 ? (i + 1) % filtered.length : 0
        );
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIndex((i) =>
          filtered.length > 0
            ? (i - 1 + filtered.length) % filtered.length
            : 0
        );
      } else if (e.key === "Enter" && filtered[activeIndex]) {
        e.preventDefault();
        onSelectTool(filtered[activeIndex]);
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, filtered, activeIndex, onSelectTool, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 px-4 pt-[12vh]"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t("nav.searchTrigger")}
        className="w-full max-w-xl overflow-hidden rounded-lg border border-outline bg-surface-container"
      >
        {/* Search Input Row */}
        <div className="flex items-center gap-2.5 border-b border-outline-variant px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-on-surface-variant" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("palette.placeholder", { count: tools.length })}
            className="flex-1 bg-transparent text-body-md text-on-surface placeholder:text-on-surface-variant focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery("")}
              className="rounded p-1 text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface"
              aria-label={t("palette.clearSearch")}
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
          <kbd
            dir="ltr"
            className="rounded border border-outline-variant bg-surface px-1.5 py-0.5 font-mono text-[11px] text-on-surface-variant"
          >
            ESC
          </kbd>
        </div>

        {/* Results */}
        <div className="max-h-[52vh] overflow-y-auto p-2">
          {filtered.length === 0 ? (
            <div className="py-10 text-center text-body-sm text-on-surface-variant">
              {t("palette.noMatches", { query })}
            </div>
          ) : (
            <ul className="flex flex-col gap-0.5">
              {filtered.map((tool, idx) => {
                const isSelected = idx === activeIndex;
                const isFav = favSet.has(tool.id);
                const title = tToolTitle(tool.id, tool.title);
                const desc = tToolDesc(tool.id, tool.description);
                return (
                  <li key={tool.id}>
                    <button
                      type="button"
                      onMouseEnter={() => setActiveIndex(idx)}
                      onClick={() => {
                        onSelectTool(tool);
                        onClose();
                      }}
                      className={cn(
                        "flex w-full items-center gap-3 rounded px-3 py-2 text-start transition-colors duration-state-change",
                        isSelected
                          ? "bg-surface-container-high text-on-surface"
                          : "text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface"
                      )}
                    >
                      <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded border border-outline-variant bg-surface text-on-surface">
                        <DynamicIcon name={tool.icon} className="h-3.5 w-3.5" />
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="truncate text-title-md text-on-surface">
                            {title}
                          </span>
                          {isFav && (
                            <Star className="h-3 w-3 shrink-0 fill-warning text-warning" />
                          )}
                        </div>
                        <p className="truncate text-body-sm text-on-surface-variant">
                          {desc}
                        </p>
                      </div>
                      <span className="shrink-0 text-label-sm text-on-surface-variant">
                        {sectionMap.get(tool.section) || tool.section}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        {/* Subtle Footer */}
        <div className="flex items-center justify-between border-t border-outline-variant bg-surface px-4 py-2 text-body-sm text-on-surface-variant">
          <span>
            {filtered.length === 1
              ? t("palette.toolCountSingular")
              : t("palette.toolCountPlural", { count: filtered.length })}
          </span>
          <span className="font-mono text-[11px]">{t("palette.hints")}</span>
        </div>
      </div>
    </div>
  );
};
