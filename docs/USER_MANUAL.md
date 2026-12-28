# PyHacks Desktop Suite — User Manual

PyHacks Desktop Suite is a fast, offline-first Windows utility suite combining **51 everyday local Python tools** across five sections inside a lightweight Tauri v2 desktop shell. Every file stays on your machine — nothing is ever uploaded to the cloud.

---

## 1. Getting Started

### First Launch
When you open **PyHacks Desktop Suite**, the app automatically starts its local Python (FastAPI) engine on an open `127.0.0.1` loopback port. Watch the footer indicator in the left sidebar: once the dot turns **green (`Ready`)**, all 51 tools are ready to use. When you close the window, the local Python engine terminates cleanly in the background.

### Adding Files & Folders (Drag-and-Drop or Native Picker)
- **Click the Dropzone** (or **Browse / Add Folder**) to open the native Windows File Explorer dialog.
- **Drag and Drop** files or entire folders directly from Windows Explorer onto any open tool workspace.
- PyHacks passes local Windows file paths directly to the local Python engine — no copying or browser file uploads occur, so large PDFs, folders, and videos open instantaneously.

### Quick Navigation & Shortcuts
- **`Ctrl+K` (Quick Search):** Press `Ctrl+K` anywhere in the app (or click **Search tools...** in the sidebar) to search all 51 tools by name, description, or section. Use `↑` / `↓` and `Enter` to open a tool immediately.
- **Favorites & Home:** Hover over any tool card and click the **star** icon to pin it to **Favorites** and your **Home** screen. Recently used tools also appear on **Home**.
- **Category Filter Pills:** Inside each section overview, use the top filter pills (e.g., `All`, `Organize`, `Convert`, `Security`, `Print`) to narrow down tools quickly.
- **Live Logs:** Long-running tools stream real-time progress and logs from Python. Click **`Idle · View logs ▾`** below the action bar to inspect or copy logs at any time.

---

## 2. Safety Guarantees

PyHacks is built to protect your files from accidental overwrites or permanent data loss:

- **Non-Destructive by Default:** Converters, PDF tools, image processors, and encryption tools never modify or overwrite your original source files. Outputs are written to a new file or subfolder beside the input (for example, `*_converted.docx`, `*_merged.pdf`, or `*_pages_1-5.pdf`).
- **Resolved Output Preview:** Before you click Run, the bottom action bar displays the exact resolved destination path on disk so you always know where output files will be written.
- **Overwrite Confirmation Gate:** PyHacks enforces exclusive file creation. If the destination file already exists, execution is locked until you either choose a different path or explicitly check **"Confirm overwrite of existing output file(s)"**.
- **Mandatory Dry-Run Preview:** Batch-modifying and cleanup tools (**Smart Bulk Renamer**, **Downloads Folder Auto-Sorter**, **Duplicate File Finder**, and **Empty Folder & Junk Cleaner**) generate an interactive preview table first. You can check or uncheck individual rows and must explicitly confirm the dry-run preview before execution unlocks.
- **Windows Recycle Bin Protection (`send2trash`):** Cleanup tools (**Duplicate File Finder** and **Empty Folder & Junk Cleaner**) never permanently delete files from disk. Selected items are sent safely to the **Windows Recycle Bin**, where you can restore them if needed.

---

## 3. On-Demand Plugins & AI Models

To keep the core installer tiny, heavy external binaries and local AI models are **not bundled** by default. Instead, PyHacks checks both your system `PATH` and its managed AppData directories (`%APPDATA%\PyHacks\bin` and `%APPDATA%\PyHacks\models`).

### How to Install or Remove Plugins
1. Open **Settings** from the bottom of the left sidebar (or click the inline **Install** card that appears when opening a tool whose plugin is missing).
2. Under **Optional Engines** or **Local AI Models**, click **Install**. A live progress bar streams download and extraction progress directly into `%APPDATA%\PyHacks`.
3. To reclaim disk space at any time, open **Settings** and click **Remove** next to any AppData-managed plugin or model.

| Plugin / Model | Approx. Size | Storage Location | Used By |
| --- | --- | --- | --- |
| **FFmpeg** | ~210 MB | `%APPDATA%\PyHacks\bin\ffmpeg` | Video → Audio (MP3) / GIF; Compress, Trim & Merge Video |
| **Tesseract OCR (`eng` + `ara`)** | ~65 MB | `%APPDATA%\PyHacks\bin\tesseract` | OCR Searchable PDF; Screen-Region OCR |
| **LibreOffice / MS Office COM** | ~250 MB *(or 0 MB if MS Office is installed)* | System MS Office COM or `%APPDATA%\PyHacks\bin\libreoffice` | Office & RTF → PDF (Batch) |
| **Background Remover (`u2net` ONNX / `rembg`)** | ~176 MB | `%APPDATA%\PyHacks\models\u2net` | Background Remover (AI) |
| **Offline Whisper (`faster-whisper`)** | `small` ~465 MB / `medium` ~1.5 GB / `large-v3-turbo` ~1.6 GB | `%APPDATA%\PyHacks\models\whisper` | Offline Transcription (Audio/Video → TXT/SRT) |

---

## 4. Tool Reference (51 Tools)

### 1. Converters (11 Tools)

| Tool | What It Does | Required Plugin |
| --- | --- | --- |
| **PDF → Word** | Convert a PDF document into an editable `.docx` Word file alongside the original. | None |
| **Images → Single PDF** | Assemble JPG, PNG, WebP, HEIC, TIFF, BMP, GIF, and PSD images into one PDF with EXIF auto-rotate and natural sorting. | None |
| **PDF → Images** | Render all pages or a page range from a PDF into PNG or JPG images at selectable DPI. | None |
| **Image Format Swapper** | Batch-convert `.webp`, `.heic`, `.avif`, `.png`, and `.jpg` images into a new output folder. | None |
| **CSV ↔ Excel ↔ JSON** | Convert between CSV, Excel (`.xlsx`), and JSON with `UTF-8-SIG` BOM export so Arabic opens cleanly in Excel. | None |
| **Markdown / Text → Styled PDF** | Convert `.md` or `.txt` files into clean multi-page styled PDFs. | None |
| **Video → Audio (MP3) / GIF** | Extract MP3 audio at a chosen bitrate or generate palette-optimized GIF clips. | FFmpeg |
| **Office & RTF → PDF (Batch)** | Batch-export Word, Excel, PowerPoint, and RTF files to PDF via Windows Office COM or LibreOffice headless. | LibreOffice / MS Office |
| **PDF → Excel** | Extract tables from PDF pages directly into an Excel (`.xlsx`) workbook. | None |
| **PDF → PowerPoint (PPTX)** | Convert PDF pages into `.pptx` slides with optional extracted text speaker notes. | None |
| **Offline Transcription (Audio/Video → TXT/SRT)** | Transcribe Arabic & English audio or video offline to `.txt` and `.srt` subtitles using `faster-whisper`. | Offline Whisper Model |

### 2. PDF Tools (20 Tools)

| Tool | What It Does | Required Plugin |
| --- | --- | --- |
| **Merge PDFs** | Combine multiple PDFs or an entire folder into one document with natural sorting and bookmark preservation. | None |
| **Extract Page Range** | Extract a range of pages from a PDF into a separate file without modifying the original. | None |
| **PDF Compressor** | Shrink PDF size using Light/Lossless stream compression or Strong image downsampling with before/after metrics. | None |
| **Page Rotator & Deleter** | Inspect visual page thumbnails, rotate individual pages (90°/180°/270°) or mark pages for deletion. | None |
| **Split Every N Pages / Bookmarks** | Split a PDF into fixed N-page chunks or automatically by top-level bookmark chapters. | None |
| **PDF Password Lock / Unlock** | Protect a PDF with AES-256 encryption or unlock a password-protected PDF. | None |
| **Watermark / Stamp Adder** | Overlay text stamps or `{page} of {total}` markers with opacity, rotation, color, and position controls. | None |
| **Extract Images & Text** | Dump raw UTF-8 text to `.txt` and/or export all embedded images into a subfolder. | None |
| **OCR Searchable PDF** | Embed an invisible searchable text layer into scanned PDFs (English + Arabic). | Tesseract OCR |
| **Crop & Resize PDF** | Trim page margins (in mm) or normalize pages to A4, Letter, A5, Legal, or custom dimensions. | None |
| **Reorder & Insert PDF Pages** | Drag-and-drop reorder pages visually and optionally insert pages from a second PDF at any position. | None |
| **Number PDF Pages** | Stamp page numbers onto headers or footers with custom format, font size, starting number, and cover-page skip. | None |
| **Add Text to PDF** | Place custom text boxes or notes on specific pages via coordinates or click-to-place preview. | None |
| **Fill & Sign PDF** | Populate interactive AcroForm fields and stamp a transparent PNG signature onto any page visually. | None |
| **True PDF Redaction** | Permanently destroy sensitive text and overlapping image pixels via PyMuPDF redaction + garbage collection. | None |
| **PDF Metadata Cleaner** | Strip author, title, creator, producer, timestamps, and XMP XML metadata before sharing. | None |
| **Compare PDFs** | Compare two PDFs with unified text diffs and red-highlighted side-by-side visual pixel diffs. | None |
| **N-up & Booklet Layout** | Impose 2-up or 4-up pages per sheet, or reorder pages into a saddle-stitch folded booklet. | None |
| **Repair & Flatten PDF** | Rebuild damaged xref tables or permanently flatten form fields and annotations. | None |
| **Grayscale / Print-Ready PDF** | Convert pages to true grayscale to save ink and normalize mixed page sizes onto A4 or Letter. | None |

### 3. Image & Media (8 Tools)

| Tool | What It Does | Required Plugin |
| --- | --- | --- |
| **Batch Resizer & Compressor** | Resize batches by max width/height and/or binary-search JPEG/WebP quality to stay under a target KB limit. | None |
| **Metadata (EXIF) Stripper** | Copy pure pixel data into fresh images with all EXIF, camera, and GPS tags removed. | None |
| **Image Grid / Collage Maker** | Arrange 2 to 9 photos into a customizable grid collage (`2×1`, `2×2`, `3×3`, etc.) with spacing and background color. | None |
| **ID / Passport Photo Maker** | Crop portraits to standard ID/passport ratios (`35×45 mm`, `2×2 in`, etc.) and tile copies onto a 300 DPI A4 sheet. | None |
| **ID Card Scanner** | Auto-detect or drag 4 corners to perspective-warp front & back ID photos onto one clean printable A4 page. | None |
| **Blur / Pixelate Regions** | Drag-to-select rectangular regions on photos or screenshots to pixelate or Gaussian-blur sensitive areas. | None |
| **Compress, Trim & Merge Video** | Lossless stream-copy trim (`-c copy`), concat merge, and 2-pass target-size compression (16/25/50 MB presets). | FFmpeg |
| **Background Remover (AI)** | Remove photo backgrounds locally using the on-demand `u2net` ONNX model. | Background Remover Model |

### 4. Files & Cleanup (8 Tools)

| Tool | What It Does | Required Plugin |
| --- | --- | --- |
| **Smart Bulk Renamer** | Batch-rename with prefix/suffix, regex find/replace, date prepend, and sequential numbering — with before/after preview. | None |
| **Downloads Folder Auto-Sorter** | Organize loose files into categorized subfolders (`PDFs`, `Images`, `Docs`, `Archives`, etc.) with preview and undo manifest. | None |
| **Duplicate File Finder** | Detect exact duplicates via size grouping + SHA-256 hashing and send selected copies safely to the Recycle Bin. | None |
| **Empty Folder & Junk Cleaner** | Scan bottom-up for empty folders and temp/junk files, review checkboxes, and send selected items to the Recycle Bin. | None |
| **Quick Zip / Unzip Batch** | Zip each selected subfolder into its own `.zip` archive, or batch-extract multiple `.zip` files into named folders. | None |
| **Disk Space Analyzer** | Fast read-only `os.scandir` scan showing largest folders and files in a drill-down breakdown tree. | None |
| **File Encrypt / Decrypt (AES-256)** | Password-based authenticated AES-256-GCM file encryption (`PBKDF2-SHA256`) saving to `.enc` without modifying originals. | None |
| **Checksum Verifier (SHA-256 / MD5)** | Compute streaming SHA-256, SHA-512, and MD5 hashes and verify file integrity against an expected checksum. | None |

### 5. Utilities (4 Tools)

| Tool | What It Does | Required Plugin |
| --- | --- | --- |
| **QR Code Generator** | Generate PNG QR codes for URLs/Text, Wi-Fi networks, and Contact vCards with live instant preview. | None |
| **Arabic Text Fixer** | Repair broken UTF-8/CP1256 mojibake (`ftfy`), normalize Unicode NFKC forms, and fix reversed/disconnected Arabic from PDFs. | None |
| **Exam & Worksheet Generator** | Import a CSV, JSON, or Markdown question bank and export shuffled exam forms (Form A/B/C) with answer keys to `.docx` or `.pdf`. | None |
| **Screen-Region OCR (Snip to Clipboard)** | Capture your screen, drag a box over any English or Arabic text, run Tesseract OCR, and copy directly to clipboard. | Tesseract OCR |
