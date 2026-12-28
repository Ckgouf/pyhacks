import React, { useEffect, useMemo, useState } from "react";
import { Star } from "lucide-react";
import { DynamicIcon } from "@/components/IconMap";
import { useI18n } from "@/i18n";
import { cn } from "@/lib/utils";
import type { SectionSpec, ToolMetadata } from "@/types/api";

interface FilterCategory {
  id: string;
  labelKey: string;
  toolIds: string[];
}

const SECTION_FILTERS: Record<string, FilterCategory[]> = {
  pdf_lifehacks: [
    {
      id: "organize",
      labelKey: "filters.organize",
      toolIds: [
        "merge_pdfs",
        "pdf_page_extractor",
        "pdf_page_rotator_deleter",
        "pdf_splitter",
        "pdf_reorder_insert",
        "pdf_crop",
      ],
    },
    {
      id: "convert",
      labelKey: "filters.convert",
      toolIds: [
        "pdf_compressor",
        "pdf_extract_assets",
        "pdf_ocr",
        "pdf_watermark",
        "pdf_number_pages",
        "pdf_add_text",
      ],
    },
    {
      id: "security",
      labelKey: "filters.security",
      toolIds: [
        "pdf_password",
        "pdf_form_fill_sign",
        "pdf_redact",
        "pdf_metadata_cleaner",
      ],
    },
    {
      id: "print",
      labelKey: "filters.print",
      toolIds: [
        "pdf_compare",
        "pdf_nup_booklet",
        "pdf_repair_flatten",
        "pdf_grayscale_print",
      ],
    },
  ],
  converters: [
    {
      id: "documents",
      labelKey: "filters.documents",
      toolIds: [
        "pdf_to_word",
        "pdf_to_excel",
        "pdf_to_pptx",
        "office_to_pdf",
        "markdown_to_pdf",
      ],
    },
    {
      id: "images",
      labelKey: "filters.images",
      toolIds: ["images_to_pdf", "pdf_to_images", "image_format_swapper"],
    },
    {
      id: "data_media",
      labelKey: "filters.data_media",
      toolIds: ["tabular_converter", "video_to_media", "offline_transcriber"],
    },
  ],
  image_media: [
    {
      id: "optimize",
      labelKey: "filters.optimize",
      toolIds: [
        "image_resizer_compressor",
        "exif_stripper",
        "background_remover",
      ],
    },
    {
      id: "layout",
      labelKey: "filters.layout",
      toolIds: ["image_collage", "id_passport_photo", "id_card_scanner"],
    },
    {
      id: "privacy_video",
      labelKey: "filters.privacy_video",
      toolIds: ["image_blur_pixelate", "video_toolkit"],
    },
  ],
  files_cleanup: [
    {
      id: "organize",
      labelKey: "filters.organize",
      toolIds: [
        "smart_bulk_renamer",
        "downloads_auto_sorter",
        "quick_zip_batch",
      ],
    },
    {
      id: "cleanup",
      labelKey: "filters.cleanup",
      toolIds: [
        "duplicate_file_finder",
        "empty_junk_cleaner",
        "disk_space_analyzer",
      ],
    },
    {
      id: "security",
      labelKey: "filters.privacy",
      toolIds: ["file_encrypt_decrypt", "checksum_verifier"],
    },
  ],
};

interface ToolCardProps {
  tool: ToolMetadata;
  isFav: boolean;
  onToggleFavorite: (toolId: string) => void;
  onSelectTool: (tool: ToolMetadata) => void;
}

const MinimalToolCard: React.FC<ToolCardProps> = ({
  tool,
  isFav,
  onToggleFavorite,
  onSelectTool,
}) => {
  const { t, tToolTitle, tToolDesc } = useI18n();
  const title = tToolTitle(tool.id, tool.title);
  const desc = tToolDesc(tool.id, tool.description);

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onSelectTool(tool)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelectTool(tool);
        }
      }}
      className="group relative flex h-full cursor-pointer flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-container p-gutter-lg text-start transition-colors duration-state-change ease-state-change hover:border-outline hover:bg-surface-container-high focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="inline-flex h-8 w-8 items-center justify-center rounded border border-outline-variant bg-surface-container-high text-on-surface">
          <DynamicIcon name={tool.icon} className="h-[17px] w-[17px]" />
        </span>

        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onToggleFavorite(tool.id);
          }}
          aria-label={isFav ? t("overview.unpinFavorite") : t("overview.pinFavorite")}
          title={isFav ? t("overview.unpinFavorite") : t("overview.pinFavorite")}
          className={cn(
            "rounded p-1 transition-opacity duration-state-change hover:text-warning focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
            isFav
              ? "opacity-100 text-warning"
              : "opacity-0 text-on-surface-variant group-hover:opacity-100"
          )}
        >
          <Star className={cn("h-4 w-4", isFav && "fill-warning")} />
        </button>
      </div>

      <div className="flex flex-col gap-1">
        <h2 className="text-title-md text-on-surface">{title}</h2>
        <p className="line-clamp-1 text-body-sm text-on-surface-variant">
          {desc}
        </p>
      </div>
    </div>
  );
};

interface SectionOverviewProps {
  mode: "section" | "home" | "favorites";
  section?: SectionSpec | null;
  sections: SectionSpec[];
  allTools: ToolMetadata[];
  tools: ToolMetadata[];
  favoriteIds: string[];
  recentIds: string[];
  onToggleFavorite: (toolId: string) => void;
  onSelectTool: (tool: ToolMetadata) => void;
  onSelectSection: (sectionId: string) => void;
}

export const SectionOverview: React.FC<SectionOverviewProps> = ({
  mode,
  section,
  sections,
  allTools,
  tools,
  favoriteIds,
  recentIds,
  onToggleFavorite,
  onSelectTool,
  onSelectSection,
}) => {
  const { t, tSectionTitle, tSectionDesc } = useI18n();
  const [activeFilter, setActiveFilter] = useState<string>("all");
  const favSet = useMemo(() => new Set(favoriteIds), [favoriteIds]);

  useEffect(() => {
    setActiveFilter("all");
  }, [mode, section?.id]);

  if (mode === "home") {
    const favTools = favoriteIds
      .map((id) => allTools.find((tItem) => tItem.id === id))
      .filter((tItem): tItem is ToolMetadata => Boolean(tItem));
    const recentTools = recentIds
      .map((id) => allTools.find((tItem) => tItem.id === id))
      .filter((tItem): tItem is ToolMetadata => Boolean(tItem))
      .slice(0, 6);

    return (
      <div className="mx-auto flex max-w-4xl flex-col gap-section px-page-margin py-section">
        <header className="flex flex-col gap-gutter-xs">
          <h1 className="text-headline-lg text-on-surface">
            {t("overview.homeTitle")}
          </h1>
          <p className="text-body-md text-on-surface-variant">
            {t("overview.homeSubtitle", {
              count: allTools.length,
              shortcut: "Ctrl+K",
            })}
          </p>
        </header>

        {favTools.length > 0 && (
          <section className="flex flex-col gap-gutter-md">
            <h2 className="text-title-md text-on-surface">
              {t("overview.favoritesHeading")}
            </h2>
            <div className="grid grid-cols-1 gap-gutter-lg sm:grid-cols-2 lg:grid-cols-3">
              {favTools.map((tool) => (
                <MinimalToolCard
                  key={tool.id}
                  tool={tool}
                  isFav={true}
                  onToggleFavorite={onToggleFavorite}
                  onSelectTool={onSelectTool}
                />
              ))}
            </div>
          </section>
        )}

        {recentTools.length > 0 && (
          <section className="flex flex-col gap-gutter-md">
            <h2 className="text-title-md text-on-surface">
              {t("overview.recentHeading")}
            </h2>
            <div className="grid grid-cols-1 gap-gutter-lg sm:grid-cols-2 lg:grid-cols-3">
              {recentTools.map((tool) => (
                <MinimalToolCard
                  key={tool.id}
                  tool={tool}
                  isFav={favSet.has(tool.id)}
                  onToggleFavorite={onToggleFavorite}
                  onSelectTool={onSelectTool}
                />
              ))}
            </div>
          </section>
        )}

        <section className="flex flex-col gap-gutter-md">
          <h2 className="text-title-md text-on-surface">
            {t("overview.browseSections")}
          </h2>
          <div className="grid grid-cols-1 gap-gutter-lg sm:grid-cols-2 lg:grid-cols-3">
            {sections.map((sec) => {
              const count = allTools.filter(
                (tItem) => tItem.section === sec.id
              ).length;
              return (
                <button
                  key={sec.id}
                  type="button"
                  onClick={() => onSelectSection(sec.id)}
                  className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-container p-gutter-lg text-start transition-colors duration-state-change hover:border-outline hover:bg-surface-container-high focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <div className="flex items-center justify-between">
                    <span className="inline-flex h-8 w-8 items-center justify-center rounded border border-outline-variant bg-surface-container-high text-on-surface">
                      <DynamicIcon name={sec.icon} className="h-[17px] w-[17px]" />
                    </span>
                    <span className="font-mono text-body-sm text-on-surface-variant tabular-nums">
                      {count}
                    </span>
                  </div>
                  <div className="flex flex-col gap-1">
                    <span className="text-title-md text-on-surface">
                      {tSectionTitle(sec.id, sec.title)}
                    </span>
                    <span className="line-clamp-1 text-body-sm text-on-surface-variant">
                      {tSectionDesc(sec.id, sec.description)}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      </div>
    );
  }

  if (mode === "favorites") {
    const favTools = favoriteIds
      .map((id) => allTools.find((tItem) => tItem.id === id))
      .filter((tItem): tItem is ToolMetadata => Boolean(tItem));

    return (
      <div className="mx-auto flex max-w-4xl flex-col gap-gutter-xl px-page-margin py-section">
        <header className="flex flex-col gap-gutter-xs">
          <h1 className="text-headline-lg text-on-surface">
            {t("overview.favoritesHeading")}
          </h1>
          <p className="text-body-md text-on-surface-variant">
            {t("overview.favoritesSubtitle")}
          </p>
        </header>

        {favTools.length === 0 ? (
          <div className="rounded-md border border-outline-variant bg-surface-container px-gutter-xl py-12 text-center">
            <Star className="mx-auto mb-3 h-5 w-5 text-on-surface-variant" />
            <p className="text-title-md text-on-surface">
              {t("overview.noFavoritesTitle")}
            </p>
            <p className="mt-1 text-body-sm text-on-surface-variant">
              {t("overview.noFavoritesHint")}
            </p>
          </div>
        ) : (
          <section className="grid grid-cols-1 items-stretch gap-gutter-lg sm:grid-cols-2 lg:grid-cols-3">
            {favTools.map((tool) => (
              <MinimalToolCard
                key={tool.id}
                tool={tool}
                isFav={true}
                onToggleFavorite={onToggleFavorite}
                onSelectTool={onSelectTool}
              />
            ))}
          </section>
        )}
      </div>
    );
  }

  const sectionId = section?.id || "";
  const filterCategories = SECTION_FILTERS[sectionId] || [];
  const visibleTools =
    activeFilter === "all" || filterCategories.length === 0
      ? tools
      : tools.filter((tItem) => {
          const cat = filterCategories.find((c) => c.id === activeFilter);
          return cat ? cat.toolIds.includes(tItem.id) : true;
        });

  const displayTitle = section
    ? tSectionTitle(section.id, section.title)
    : "";
  const displayDesc = section
    ? tSectionDesc(section.id, section.description)
    : "";

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-gutter-xl px-page-margin py-section">
      {/* Section Header */}
      <header className="flex flex-col gap-gutter-lg">
        <div className="flex flex-col gap-gutter-xs">
          <h1 className="text-headline-lg text-on-surface">{displayTitle}</h1>
          <p className="text-body-md text-on-surface-variant">{displayDesc}</p>
        </div>

        {/* Filter Pill Bar */}
        {filterCategories.length > 0 && (
          <div
            className="flex flex-wrap items-center gap-gutter-sm"
            role="tablist"
            aria-label={displayTitle}
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeFilter === "all"}
              onClick={() => setActiveFilter("all")}
              className={cn(
                "rounded-full px-3 py-1 text-label-sm transition-colors duration-state-change",
                activeFilter === "all"
                  ? "bg-primary text-on-primary"
                  : "border border-outline-variant bg-surface-container text-on-surface-variant hover:border-outline hover:text-on-surface"
              )}
            >
              {t("filters.all")}
            </button>
            {filterCategories.map((cat) => {
              const isSelected = activeFilter === cat.id;
              return (
                <button
                  key={cat.id}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  onClick={() => setActiveFilter(cat.id)}
                  className={cn(
                    "rounded-full px-3 py-1 text-label-sm transition-colors duration-state-change",
                    isSelected
                      ? "bg-primary text-on-primary"
                      : "border border-outline-variant bg-surface-container text-on-surface-variant hover:border-outline hover:text-on-surface"
                  )}
                >
                  {t(cat.labelKey)}
                </button>
              );
            })}
          </div>
        )}
      </header>

      {/* 3-Column Grid of Minimalist Tool Cards */}
      <section
        className="grid grid-cols-1 items-stretch gap-gutter-lg sm:grid-cols-2 lg:grid-cols-3"
        aria-label={displayTitle}
      >
        {visibleTools.map((tool) => (
          <MinimalToolCard
            key={tool.id}
            tool={tool}
            isFav={favSet.has(tool.id)}
            onToggleFavorite={onToggleFavorite}
            onSelectTool={onSelectTool}
          />
        ))}
      </section>
    </div>
  );
};
