# PyHacks Desktop Suite

[![CI](https://github.com/Ckgouf/pyhacks/actions/workflows/ci.yml/badge.svg)](https://github.com/Ckgouf/pyhacks/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Ckgouf/pyhacks)](https://github.com/Ckgouf/pyhacks/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-zinc.svg)](LICENSE)

A modular, offline-first Windows desktop utility suite combining **51 everyday local Python tools** across five sections inside a lightweight **Tauri v2 + React (TypeScript) + FastAPI** desktop shell.

All processing runs **100% locally** on your machine. Native Windows file/folder paths are passed directly to the local Python engine over loopback (`127.0.0.1`) — zero cloud uploads, zero browser file copying, and non-destructive outputs by default. Includes full **English** and **Arabic (`العربية` / RTL)** interface support and a built-in **User Manual**.

---

## Download & Install (Windows — No Python Required)

Download the latest standalone 1-click Windows installer from **[GitHub Releases](https://github.com/Ckgouf/pyhacks/releases)**:

- **`PyHacks Desktop Suite_0.6.0_x64-setup.exe`** *(Recommended NSIS Installer)*
- **`PyHacks Desktop Suite_0.6.0_x64_en-US.msi`** *(Windows MSI Installer)*

The standalone installer bundles an embedded Python 3.13 runtime and all core libraries — **no Python, Node.js, or Rust installation is required**. Heavy optional tools (`FFmpeg`, `Tesseract OCR`, `LibreOffice`, `u2net`, `faster-whisper`) remain lightweight and install on demand from **Settings → Plugins**.

---

## Screenshots

| Section Overview (PDF Tools) | Tool Workspace (Merge PDFs) |
| --- | --- |
| ![Section Overview](docs/screenshots/section-overview.png) | ![Tool Workspace](docs/screenshots/tool-workspace.png) |

| Settings & On-Demand Plugins | Arabic RTL Interface |
| --- | --- |
| ![Settings and Plugins](docs/screenshots/settings-plugins.png) | ![Arabic RTL Mode](docs/screenshots/arabic-rtl.png) |

---

## Feature Overview (51 Tools Across 5 Sections)

See the complete tool table and safety guide in **[docs/USER_MANUAL.md](docs/USER_MANUAL.md)** (also accessible in-app via the `?` button in the sidebar footer).

### 1. Converters (11 Tools)
- **PDF → Word** (`.docx`), **PDF → Excel** (`.xlsx`), **PDF → PowerPoint** (`.pptx`)
- **Images → Single PDF** (`JPG`, `PNG`, `WebP`, `HEIC`, `TIFF`, `BMP`, `GIF`, `PSD` with EXIF auto-rotate & natural sorting)
- **PDF → Images** (full doc or page range at selectable DPI)
- **Image Format Swapper** (`.webp`, `.heic`, `.avif`, `.png`, `.jpg`)
- **CSV ↔ Excel ↔ JSON** (`UTF-8-SIG` BOM export so Arabic opens cleanly in Excel)
- **Markdown / Text → Styled PDF**
- **Office & RTF → PDF (Batch)** *(Windows MS Office COM / on-demand LibreOffice)*
- **Video → Audio (MP3) / GIF** *(on-demand FFmpeg)*
- **Offline Transcription (Audio/Video → TXT/SRT)** *(on-demand `faster-whisper` for Arabic & English)*

### 2. PDF Tools (20 Tools)
- **Organize:** Merge PDFs (natural sort + bookmarks), Extract Page Range, Page Rotator & Deleter (visual thumbnails), Split Every N Pages / by Bookmarks, Reorder & Insert Pages (drag-and-drop), Crop & Resize PDF
- **Convert & Edit:** PDF Compressor (lossless & strong image downsampling), Watermark / Stamp Adder, Extract Images & Text, OCR Searchable PDF *(on-demand Tesseract `eng+ara`)*, Number PDF Pages, Add Text to PDF (click-to-place preview)
- **Security:** PDF Password Lock / Unlock (AES-256), Fill & Sign PDF (AcroForms + PNG signature placement), True PDF Redaction (`apply_redactions()` + garbage collection), PDF Metadata Cleaner
- **Print & Inspect:** Compare PDFs (unified text diff + visual pixel diff), N-up & Booklet Layout, Repair & Flatten PDF, Grayscale / Print-Ready PDF

### 3. Image & Media (8 Tools)
- **Optimize:** Batch Resizer & Compressor (dimension or target KB binary search), Metadata (EXIF) Stripper, Background Remover (AI) *(on-demand `u2net` ONNX)*
- **Layout & IDs:** Image Grid / Collage Maker (`2×1`–`3×3`), ID / Passport Photo Maker (A4 print tiling), ID Card Scanner (4-corner OpenCV/perspective warp)
- **Privacy & Video:** Blur / Pixelate Regions (interactive drag-to-select), Compress, Trim & Merge Video *(on-demand FFmpeg)*

### 4. Files & Cleanup (8 Tools)
- **Organize:** Smart Bulk Renamer (regex/prefix/suffix/date/sequential with before/after preview), Downloads Folder Auto-Sorter (categorized move plan + undo manifest), Quick Zip / Unzip Batch
- **Cleanup (Recycle Bin Safe):** Duplicate File Finder (size + SHA-256 → Recycle Bin), Empty Folder & Junk Cleaner (bottom-up scan → Recycle Bin), Disk Space Analyzer (interactive drill-down tree)
- **Privacy:** File Encrypt / Decrypt (AES-256-GCM + PBKDF2), Checksum Verifier (`SHA-256`, `SHA-512`, `MD5`)

### 5. Utilities (4 Tools)
- **QR Code Generator** (URL/Text, Wi-Fi, Contact vCard with live preview)
- **Arabic Text Fixer** (`ftfy` mojibake repair, Unicode NFKC normalization, PDF reversed/disconnected Arabic fixer)
- **Exam & Worksheet Generator** (CSV/JSON/Markdown question bank → shuffled Forms A/B/C + answer keys to `.docx`/`.pdf`)
- **Screen-Region OCR** (screen capture snip → Tesseract `eng+ara` → auto-copy to clipboard)

---

## Architecture

```text
pyhacks-app/
├── src/                  # React 18 + TypeScript + Tailwind CSS (Matte Charcoal UI + EN/AR i18n)
│   ├── components/       # Sidebar, CommandPalette (Ctrl+K), SectionOverview, ToolWorkspace,
│   │   ├── panels/       # 14 specialized interactive editors, previews, and dry-run tables
│   │   └── ui/           # Minimal matte UI primitives
│   ├── i18n/             # en.json, ar.json, and React RTL/LTR context
│   └── lib/              # Tauri native dialogs/IPC, FastAPI client, SSE streaming, local prefs
├── src-tauri/            # Tauri v2 (Rust) desktop shell & embedded Python lifecycle manager
├── backend/              # FastAPI local engine (127.0.0.1 ephemeral port)
│   ├── app/
│   │   ├── core/         # On-demand plugin & AI model manager (%APPDATA%\PyHacks)
│   │   └── tools/        # 51 self-registering ToolSpec pure-Python modules
│   └── tests/            # End-to-end & release QA pytest suite (35 tests)
├── scripts/              # Standalone embedded Python staging script for 1-click installers
└── docs/                 # USER_MANUAL.md, UI_SPEC.md, and screenshots
```

### Key Architectural Highlights
- **Zero File Uploads:** Tauri's `@tauri-apps/plugin-dialog` and native drag-and-drop pass local OS paths directly to FastAPI via JSON.
- **Managed Lifecycle:** Tauri spawns the local FastAPI server on an open `127.0.0.1` port at startup, waits for `/health`, and terminates the process tree cleanly on window close.
- **Live SSE Streaming:** Long-running operations stream real-time progress and timestamped logs via Server-Sent Events (`/api/jobs/{id}/events`).
- **Safety First:** Non-destructive default outputs, explicit overwrite confirmation, mandatory dry-run preview gates, and Recycle Bin protection (`send2trash`).
- **On-Demand Heavy Dependencies:** Optional binaries (`FFmpeg`, `Tesseract`, `LibreOffice`) and AI models (`u2net`, `faster-whisper`) download on demand into `%APPDATA%\PyHacks` and can be removed in **Settings**.

---

## Local Development & Building From Source (Windows)

### Prerequisites
- **Node.js** 20+ & **npm**
- **Python** 3.11+ (tested on Python 3.13)
- **Rust** toolchain (`rustup`) & **Visual Studio C++ Build Tools**

### 1. Install Frontend Dependencies
```powershell
npm install
```

### 2. Set Up the Python Backend Virtual Environment
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd ..
```

### 3. Run Tests & Type-Check
```powershell
# Frontend TypeScript & Vite build check
npm run build

# Backend pytest suite (35 tests)
cd backend
.\.venv\Scripts\python.exe -m pytest -v
cd ..
```

### 4. Run Desktop App in Development Mode
```powershell
npm run tauri dev
```

### 5. Build Standalone 1-Click Windows Installers
```powershell
npm run build:standalone
```
This stages the embedded Python 3.13 runtime + `backend/` into `src-tauri/resources/backend/` and builds self-contained Windows installers in `src-tauri/target/release/bundle/`:
- **NSIS Installer:** `src-tauri/target/release/bundle/nsis/` (`.exe`)
- **MSI Package:** `src-tauri/target/release/bundle/msi/` (`.msi`)

---

## License

Licensed under the [MIT License](LICENSE).
