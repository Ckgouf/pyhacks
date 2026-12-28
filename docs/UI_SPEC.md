# PyHacks Desktop Suite — UI Architecture & Design Handoff (`v0.6.0`)

Use this document to restyle, redesign, or tweak the **PyHacks Desktop Suite** frontend without breaking its **Tauri v2** native desktop shell or **FastAPI** backend contracts.

---

## 1. Tech Stack & Hard Constraints

- **Shell:** Tauri v2 (`1220×780` default window, `940×620` min size, native OS drag-and-drop enabled).
- **Frontend:** React 18 + TypeScript + Vite 6 + Tailwind CSS v3.4 + `class-variance-authority` + `clsx` + `tailwind-merge` + `lucide-react`.
- **UI Primitives:** Custom shadcn/ui-style components in `src/components/ui/` (`Button`, `Badge`, `Card`, `Input`, `Switch`, `Progress`).
- **CRITICAL DATA-FLOW RULE:** Never use browser `<input type="file">` multipart uploads. All file/folder selection MUST use the wrappers in `src/lib/tauri.ts` (`pickSingleFile`, `pickMultipleFiles`, `pickFolder`, `pickSaveFile`, `subscribeDragDrop`) which return local Windows paths passed as JSON to FastAPI.
- **CRITICAL SAFETY RULE:**
  - Non-destructive tools show a live **Output Preview** and block execution if `preview.output_exists === true` until the user checks the explicit **Overwrite confirmation**.
  - Cleanup/rename tools (`requires_preview_confirmation: true`) MUST render a dry-run preview table/group view and block execution until the user checks **Dry-Run Confirmation**.

---

## 2. Current Visual Theme & Design Tokens

Defined in `src/index.css` and `tailwind.config.ts` (dark mode is forced via `<html class="dark">` in `index.html`):

| Token | HSL Value | Approx Hex | Usage |
| :--- | :--- | :--- | :--- |
| `--background` | `240 10% 4%` | `#09090b` | Main app canvas |
| `--card` | `240 8% 7%` | `#111114` | Elevated cards & panels |
| Sidebar surface | custom | `#0c0c0f` | Left navigation rail & top bar |
| Terminal console | custom | `#070709` | Live SSE log output box |
| `--foreground` | `0 0% 96%` | `#f5f5f5` | Primary text |
| `--muted-foreground` | `240 5% 62%` | `#9999a6` | Secondary labels & hints |
| `--primary` | `239 84% 67%` | `#6366f1` | Indigo primary actions & active nav |
| `--secondary` | `240 6% 13%` | `#1f1f24` | Secondary buttons & chips |
| `--border` / `--input` | `240 6% 16%` | `#27272c` | 1px hairline borders |
| `--destructive` | `0 72% 51%` | `#dc2626` | Errors, Redaction, Recycle Bin CTA |
| Accent emerald | Tailwind `emerald-400/500` | `#10b981` | Output paths, success, non-destructive badge |
| Accent amber | Tailwind `amber-400/500` | `#f59e0b` | Favorites star, overwrite/dry-run warnings |
| `--radius` | `0.625rem` (`10px`) | — | Card & control border radius |

- **Typography:**
  - UI Sans: `Inter`, `Segoe UI Variable`, `Segoe UI`, `system-ui`, `sans-serif`
  - Paths & Logs Mono: `Cascadia Code`, `JetBrains Mono`, `Consolas`, `monospace`

---

## 3. Global Window Layout

```text
+---------------------------------------------------------------------------------+
| SIDEBAR (w-72, fixed)    | MAIN WORKSPACE (flex-1, overflow-y-auto)             |
|--------------------------|------------------------------------------------------|
| [Zap] PyHacks Suite v0.6 | (When in Tool View: Sticky Breadcrumb Header Bar)    |
| 51 Local Python Utilities|  <- Section / [Icon] Tool Title | [Star] [Safe][Rst] |
|--------------------------|------------------------------------------------------|
| [Search all 51 tools...] |                                                      |
|                          |  VIEW A: SectionOverview (max-w-5xl)                 |
| * Favorites (if pinned)  |   Section Header + 3-column Tool Card Grid           |
| * Recent (last 4 used)   |                                                      |
|                          |  VIEW B: ToolWorkspace (max-w-6xl, 12-col grid)      |
| SECTIONS                 |   +-- Left (lg:col-span-7) --+-- Right (col-span-5)-+|
|  > Converters       (11) |   | [Missing Plugin Banner]  | [QR / Disk / Diff]   ||
|  > PDF Lifehacks    (20) |   | [DynamicToolForm Card]   | [Execution Status]   ||
|    - Merge PDFs          |   | [Interactive Editor]     |  Progress Bar        ||
|    - Extract Pages ...   |   | [Output Preview Card]    |  Success + Explorer  ||
|  > Image & Media     (8) |   |  Overwrite / Dry-Run Ack | [Live SSE Log Box]   ||
|  > Files & Cleanup   (8) |   |  [ Run Tool Button ]     |  Timestamps + Copy   ||
|  > Text & Utilities  (4) |   +--------------------------+----------------------+|
|--------------------------|                                                      |
| [Gear] Settings & Plugins|  VIEW C: SettingsPluginsPage (max-w-4xl)             |
|--------------------------|   External Binaries (AppData\PyHacks\bin)            |
| (o) Backend Ready        |   Heavy AI Models (AppData\PyHacks\models)           |
| 127.0.0.1:xxxxx · Py3.13 |   Workspace Preferences (Clear Recents / Prefs)      |
+---------------------------------------------------------------------------------+
```

---

## 4. Screens & Views Breakdown

### A. Startup & Error States (`src/App.tsx`)
- **Starting:** Centered PyHacks gradient emblem + `"Starting PyHacks Engine"` + spinner while Tauri spawns FastAPI and waits for `/health`.
- **Backend Error:** Centered red-bordered diagnostic card showing `backendInfo.error`, scrollable `recentLogs`, and a **Retry Backend Startup** button.

### B. Sidebar (`src/components/Sidebar.tsx`)
- **Brand Header:** Gradient indigo-to-emerald Zap icon, title, `v0.6` badge, dynamic tool count (`51 Local Python Utilities`).
- **Live Search Input:** Filters all 51 tools by title/description inline in the sidebar.
- **Quick Access:** **Favorites** (amber star) and **Recent** (last 4 tools, persisted in `localStorage` via `src/lib/prefs.ts`).
- **5 Collapsible/Expandable Sections:** Clicking a section opens `SectionOverview` and expands its child tool list in the sidebar.
- **Footer:** **Settings & Plugins** button + live Backend Status indicator (green/amber/red dot, `127.0.0.1:<port>`, Python version, restart icon on error).

### C. Section Overview (`src/components/SectionOverview.tsx`)
- Section icon tile, title, tool count badge, description.
- Responsive 1/2/3-column card grid (`sm:grid-cols-2 lg:grid-cols-3`).
- Each Tool Card shows: icon tile, star/pin favorite toggle (hover or pinned), arrow indicator, title, 2-line description, and safety/plugin badge (`Non-destructive`, `Dry-run preview`, `Dry-run + Recycle Bin`, or `On-demand: <binary>`).

### D. Tool Workspace (`src/components/ToolWorkspace.tsx`)
- **Window Drag-and-Drop Overlay:** Full-bleed dashed indigo overlay (`backdrop-blur-sm`) when dragging files/folders over the Tauri window.
- **Top Breadcrumb Bar:** Back to section button, active tool icon + title, Favorite pin toggle, safety badge (`Non-destructive` / `Recycle Bin Safe`), Reset button.
- **Left Column (`lg:col-span-7`):**
  1. `MissingDependencyCard` (when an external binary/AI model is missing — inline **Install [Plugin] (~XX MB)** button with SSE progress bar).
  2. `DynamicToolForm` (auto-renders fields from `ToolMetadata.inputs`, supporting `visible_when` conditional visibility):
     - `file` (native picker + dropzone + `pdf_info` badge showing pages, bookmarks, size, or encrypted warning)
     - `folder` (text path + native Browse Folder button)
     - `files` / `files_or_folders` (Add Files / Add Folder + reorderable Up/Down/Remove list)
     - `save_file` (optional path override + native Save dialog)
     - `select`, `integer`, `number`, `text`, `textarea`, `password` (with show/hide eye toggle), `boolean` (`Switch`), `color` (native swatch + hex input).
  3. **Mode-Specific Interactive Panel** (rendered based on `tool.ui_mode`, see Section 5).
  4. **Output Preview & Run Card:** Debounced `POST /api/tools/{id}/preview`, monospace destination paths, collapsible resolved input sequence, validation error list, **Dry-Run Confirmation** checkbox (cleanup/rename tools), **Overwrite Confirmation** checkbox (existing outputs), and primary **Run** button.
- **Right Column (`lg:col-span-5`):**
  1. **Mode-Specific Output Panel** (`QrLivePreviewCard`, `DiskAnalyzerPanel`, or `PdfCompareResultPanel`).
  2. **Execution Status Card:** Status badge (`Idle` / `Running` / `Completed` / `Failed`), animated `Progress` bar, emerald completion banner with before/after size metrics, **Copy Result Text** button (when applicable), and one-click **Show in Explorer** + **Open** native buttons.
  3. **Live Log Output Card:** Terminal-style `h-72` scrollable console streaming real-time SSE `log` events with timestamps, color-coded levels, auto-scroll, and **Copy** button.

### E. Settings & On-Demand Plugins (`src/components/SettingsPluginsPage.tsx`)
- **External Tool Binaries (`%APPDATA%\PyHacks\bin`):** `FFmpeg`, `Tesseract OCR (eng + ara)`, `LibreOffice / MS Office` (auto-detects Windows Office COM).
- **Heavy On-Demand AI Models (`%APPDATA%\PyHacks\models`):** `Background Remover Model (u2net ONNX, ~176 MB)` and `Offline Whisper Model (faster-whisper)` with inline model-size dropdown (`small` / `medium` / `large-v3-turbo`).
- Each plugin row displays source badge (`AppData Managed`, `Microsoft Office COM`, `System PATH`, `Not Installed`), resolved path, managed disk usage, tools using it, **Install** (with live SSE progress & log snippet), and **Uninstall** (for AppData-managed items).
- **Workspace Preferences:** Clear Recent History & Reset Remembered Tool Preferences.

---

## 5. Interactive UI Modes (`ToolUiMode`)

| `ui_mode` | Used By | Component File | Behavior |
| :--- | :--- | :--- | :--- |
| `standard` | Most tools (37 tools) | `DynamicToolForm.tsx` | Pure registry-driven form + output preview |
| `page_editor` | Page Rotator & Deleter | `panels/PdfPageEditorPanel.tsx` | Thumbnail grid with per-page +90° rotate & delete toggle |
| `page_reorder` | Reorder & Insert PDF Pages | `panels/PdfVisualPanels.tsx` | Drag-and-drop thumbnail grid + Reverse/Reset buttons |
| `pdf_annotator` | Add Text to PDF | `panels/PdfVisualPanels.tsx` | Rendered PDF page — click anywhere to place text coordinates |
| `pdf_form_sign` | Fill & Sign PDF | `panels/PdfVisualPanels.tsx` | Auto-detected AcroForm inputs + click-to-place PNG signature |
| `pdf_redactor` | True PDF Redaction | `panels/PdfVisualPanels.tsx` | Multi-page preview — drag to draw black redaction boxes |
| `pdf_compare` | Compare PDFs | `panels/PdfVisualPanels.tsx` | Side-by-side visual diff images + colorized unified text diff |
| `id_scanner` | ID Card Scanner | `panels/ImageInteractivePanels.tsx` | SVG quad + 4 draggable corner handles (OpenCV auto-detected) |
| `image_redactor` | Blur / Pixelate Regions | `panels/ImageInteractivePanels.tsx` | Drag-to-draw rectangular blur/pixelate boxes on screenshots |
| `screen_ocr` | Screen-Region OCR | `panels/ImageInteractivePanels.tsx` | Capture Now / 3s delay → drag crop box → OCR + auto clipboard |
| `disk_analyzer` | Disk Space Analyzer | `panels/DiskAnalyzerPanel.tsx` | Drill-down folder tree with % usage bars + Largest Files tab |
| `dry_run_table` | Bulk Renamer, Auto-Sorter, Empty/Junk Cleaner | `panels/DryRunPreviewPanel.tsx` | Selectable before/after / move / cleanup preview table |
| `duplicate_finder` | Duplicate File Finder | `panels/DuplicateFinderPanel.tsx` | Grouped SHA-256 duplicate cards with auto-keep + Recycle Bin checkboxes |
| `qr_generator` | QR Code Generator | `panels/QrPreviewPanel.tsx` | URL / Wi-Fi / vCard tabs + live base64 PNG QR preview |

---

## 6. Frontend File Map (What to Edit vs Keep Intact)

### Safe to Restyle / Redesign Freely
- `index.html` & `src/index.css` & `tailwind.config.ts` (colors, fonts, radius, dark/light themes)
- `src/components/ui/*` (`button.tsx`, `badge.tsx`, `card.tsx`, `input.tsx`, `switch.tsx`, `progress.tsx`)
- `src/components/Sidebar.tsx`
- `src/components/SectionOverview.tsx`
- `src/components/ToolWorkspace.tsx`
- `src/components/DynamicToolForm.tsx`
- `src/components/SettingsPluginsPage.tsx`
- `src/components/panels/*` (`PdfPageEditorPanel.tsx`, `PdfVisualPanels.tsx`, `ImageInteractivePanels.tsx`, `DiskAnalyzerPanel.tsx`, `DryRunPreviewPanel.tsx`, `DuplicateFinderPanel.tsx`, `QrPreviewPanel.tsx`, `MissingDependencyCard.tsx`)

### Keep Contracts Intact (API & Tauri Bridges)
- `src/types/api.ts` — TypeScript contracts matching FastAPI Pydantic models
- `src/lib/api.ts` — FastAPI REST + SSE (`EventSource`) client
- `src/lib/tauri.ts` — Tauri v2 native dialog, drag-drop, Explorer reveal, and backend lifecycle IPC
- `src/lib/prefs.ts` — `localStorage` Favorites, Recents, and tool option persistence
- `src/components/IconMap.tsx` — Lucide icon registry mapped by backend `icon` strings

---

## 7. Ideas / Directions for Tweaking the UI
If you hand this file to another design tool, here are great directions to explore:
1. **Visual Polish:** Add subtle glassmorphism / Windows 11 Mica-inspired depth, custom titlebar integration, or a light/dark theme switcher.
2. **Home Dashboard:** Add a dedicated landing dashboard showing Pinned Favorites, Recent Runs, and quick-drop "What do you want to do with this file?" smart routing.
3. **Compact / Dense Mode:** Add a denser list view option for `PDF Lifehacks` (20 tools) with category sub-groups (Organize, Convert, Security, Print).
4. **Command Palette (`Ctrl+K`):** Quick keyboard launcher to jump to any of the 51 tools instantly.
