"""On-demand external binary & AI model plugin manager (FFmpeg, Tesseract, LibreOffice/MS Office, rembg u2net, faster-whisper)."""

from __future__ import annotations

import importlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from ..jobs import JobContext
from ..models import ExternalDependency, PluginStatus, ToolResult


FFMPEG_ESSENTIALS_ZIP_URL = (
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
)
TESSDATA_FAST_BASE = (
    "https://github.com/tesseract-ocr/tessdata_fast/raw/main"
)
UB_MANNHEIM_RELEASES_API = (
    "https://api.github.com/repos/UB-Mannheim/tesseract/releases/latest"
)
LIBREOFFICE_DOWNLOAD_INDEX = (
    "https://download.documentfoundation.org/libreoffice/stable/"
)
REMBG_U2NET_URL = (
    "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx"
)


def get_managed_bin_dir() -> Path:
    """Return %APPDATA%/PyHacks/bin (or PYHACKS_BIN_DIR override for tests)."""
    override = os.environ.get("PYHACKS_BIN_DIR")
    if override:
        base = Path(override)
    else:
        appdata = os.environ.get("APPDATA")
        base = (Path(appdata) / "PyHacks" / "bin") if appdata else (Path.home() / ".pyhacks" / "bin")
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_managed_models_dir() -> Path:
    """Return %APPDATA%/PyHacks/models (or PYHACKS_MODELS_DIR override for tests)."""
    override = os.environ.get("PYHACKS_MODELS_DIR")
    if override:
        base = Path(override)
    else:
        appdata = os.environ.get("APPDATA")
        base = (Path(appdata) / "PyHacks" / "models") if appdata else (Path.home() / ".pyhacks" / "models")
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_managed_packages_dir(plugin_id: str | None = None, create: bool = False) -> Path:
    """Return %APPDATA%/PyHacks/packages (or plugin subfolder) for on-demand Python AI runtimes."""
    override = os.environ.get("PYHACKS_PACKAGES_DIR")
    if override:
        base = Path(override)
    else:
        appdata = os.environ.get("APPDATA")
        base = (Path(appdata) / "PyHacks" / "packages") if appdata else (Path.home() / ".pyhacks" / "packages")
    target = (base / plugin_id) if plugin_id else base
    if create:
        target.mkdir(parents=True, exist_ok=True)
    return target


def register_managed_packages_on_sys_path() -> None:
    """Ensure any installed on-demand Python runtime directories are importable."""
    root = get_managed_packages_dir(create=False)
    if root.is_dir():
        for child in sorted(root.iterdir()):
            if child.is_dir():
                p = str(child)
                if p not in sys.path:
                    sys.path.insert(0, p)


def _has_python_module(module_name: str) -> bool:
    register_managed_packages_on_sys_path()
    return importlib.util.find_spec(module_name) is not None


def _ensure_python_package(
    plugin_id: str,
    module_name: str,
    pip_spec: str,
    ctx: JobContext,
    pct_start: float = 5.0,
    pct_end: float = 40.0,
) -> Path | None:
    if _has_python_module(module_name):
        return None

    pkg_dir = get_managed_packages_dir(plugin_id, create=True)
    ctx.log(f"Installing on-demand Python runtime '{pip_spec}' into {pkg_dir} ...")
    ctx.progress(int(pct_start), 100, f"Installing {pip_spec} runtime...", percent=pct_start)

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    env = os.environ.copy()
    env["PYTHONNOUSERSITE"] = "1"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-compile",
            "--no-user",
            "--target",
            str(pkg_dir),
            pip_spec,
        ],
        capture_output=True,
        text=True,
        env=env,
        creationflags=creation_flags,
    )
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise RuntimeError(f"Failed to install Python runtime '{pip_spec}': {err_tail}")

    if str(pkg_dir) not in sys.path:
        sys.path.insert(0, str(pkg_dir))
    importlib.invalidate_caches()
    if not _has_python_module(module_name):
        raise RuntimeError(f"Installed '{pip_spec}' but '{module_name}' could not be imported.")

    ctx.log(f"Runtime '{pip_spec}' ready.", level="success")
    ctx.progress(int(pct_end), 100, f"{pip_spec} runtime installed.", percent=pct_end)
    return pkg_dir


register_managed_packages_on_sys_path()


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, _dirs, files in os.walk(path):
        for fname in files:
            try:
                total += (Path(root) / fname).stat().st_size
            except OSError:
                pass
    return total


def detect_ms_office_com() -> dict[str, bool]:
    """Check Windows registry for Word, PowerPoint, and Excel COM ProgIDs."""
    result = {"word": False, "powerpoint": False, "excel": False}
    if os.name != "nt":
        return result
    try:
        import winreg

        for key_name, prog_id in (
            ("word", "Word.Application"),
            ("powerpoint", "PowerPoint.Application"),
            ("excel", "Excel.Application"),
        ):
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id):
                    result[key_name] = True
            except OSError:
                result[key_name] = False
    except Exception:  # noqa: BLE001
        pass
    return result


def _find_binary_in_dir(root: Path, binary_names: tuple[str, ...]) -> Path | None:
    if not root.exists():
        return None
    for name in binary_names:
        direct = root / name
        if direct.is_file():
            return direct
    for cur_root, _dirs, files in os.walk(root):
        lower_map = {f.lower(): f for f in files}
        for name in binary_names:
            if name.lower() in lower_map:
                return Path(cur_root) / lower_map[name.lower()]
    return None


def _stream_download(
    url: str,
    dest: Path,
    ctx: JobContext,
    label: str,
    pct_start: float = 5.0,
    pct_end: float = 75.0,
) -> None:
    ctx.log(f"Downloading {label} from {url} ...")
    with httpx.Client(follow_redirects=True, timeout=180.0) as client:
        with client.stream("GET", url) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length") or 0)
            downloaded = 0
            last_reported = -1.0
            with dest.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=131072):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        frac = downloaded / total
                        pct = pct_start + frac * (pct_end - pct_start)
                        if pct - last_reported >= 2.0 or downloaded == total:
                            last_reported = pct
                            mb_done = downloaded / (1024 * 1024)
                            mb_tot = total / (1024 * 1024)
                            ctx.progress(
                                downloaded,
                                total,
                                f"Downloading {label}: {mb_done:.1f} / {mb_tot:.1f} MB",
                                percent=pct,
                            )
                    elif downloaded % (5 * 1024 * 1024) < 131072:
                        mb_done = downloaded / (1024 * 1024)
                        ctx.progress(
                            downloaded,
                            0,
                            f"Downloading {label}: {mb_done:.1f} MB",
                            percent=(pct_start + pct_end) / 2,
                        )


@dataclass(frozen=True)
class PluginDefinition:
    id: str
    name: str
    description: str
    binary: str
    binary_candidates: tuple[str, ...]
    system_paths: tuple[str, ...]
    approx_size_mb: int
    used_by: tuple[str, ...]
    category: Literal["binary", "model"] = "binary"


PLUGIN_DEFS: dict[str, PluginDefinition] = {
    "ffmpeg": PluginDefinition(
        id="ffmpeg",
        name="FFmpeg",
        description="Portable audio/video encoder for Video -> MP3/GIF and Compress/Trim/Merge Video.",
        binary="ffmpeg",
        binary_candidates=("ffmpeg.exe", "ffmpeg"),
        system_paths=(
            r"C:\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        ),
        approx_size_mb=95,
        used_by=("Video -> Audio (MP3) / GIF", "Compress, Trim & Merge Video"),
        category="binary",
    ),
    "tesseract": PluginDefinition(
        id="tesseract",
        name="Tesseract OCR (English + Arabic)",
        description="OCR engine with eng + ara language models for Searchable PDFs and Screen-Region OCR.",
        binary="tesseract",
        binary_candidates=("tesseract.exe", "tesseract"),
        system_paths=(
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ),
        approx_size_mb=55,
        used_by=("OCR Searchable PDF", "Screen-Region OCR"),
        category="binary",
    ),
    "libreoffice": PluginDefinition(
        id="libreoffice",
        name="LibreOffice / MS Office",
        description="Headless Office converter for Word, Excel, PowerPoint & RTF -> PDF (auto-uses MS Office if installed).",
        binary="soffice",
        binary_candidates=("soffice.exe", "soffice.com", "soffice"),
        system_paths=(
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        ),
        approx_size_mb=290,
        used_by=("Office & RTF -> PDF (Batch)",),
        category="binary",
    ),
    "rembg_u2net": PluginDefinition(
        id="rembg_u2net",
        name="Background Remover Model (u2net ONNX)",
        description="On-demand U2-Net ONNX neural model (~176 MB) stored in %APPDATA%\\PyHacks\\models for local background removal.",
        binary="u2net.onnx",
        binary_candidates=("u2net.onnx",),
        system_paths=(),
        approx_size_mb=176,
        used_by=("Background Remover (AI)",),
        category="model",
    ),
    "whisper_models": PluginDefinition(
        id="whisper_models",
        name="Offline Whisper Model (faster-whisper)",
        description="On-demand CTranslate2 Whisper model (int8 CPU) stored in %APPDATA%\\PyHacks\\models\\whisper for Arabic/English transcription.",
        binary="whisper",
        binary_candidates=("model.bin",),
        system_paths=(),
        approx_size_mb=465,
        used_by=("Offline Transcription (Audio/Video -> TXT/SRT)",),
        category="model",
    ),
}


def get_u2net_model_path() -> Path:
    return get_managed_models_dir() / "u2net.onnx"


def get_whisper_models_dir(create: bool = False) -> Path:
    d = get_managed_models_dir() / "whisper"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def list_installed_whisper_sizes() -> list[str]:
    root = get_whisper_models_dir(create=False)
    found: list[str] = []
    if root.is_dir():
        for child in sorted(root.iterdir()):
            if child.is_dir() and _find_binary_in_dir(child, ("model.bin",)):
                found.append(child.name)
    return found


def resolve_plugin_status(plugin_id: str) -> PluginStatus:
    defn = PLUGIN_DEFS[plugin_id]

    # Model-category plugins live under %APPDATA%/PyHacks/models (+ optional on-demand packages)
    if plugin_id == "rembg_u2net":
        model_file = get_u2net_model_path()
        pkg_dir = get_managed_packages_dir("rembg_u2net", create=False)
        model_ok = model_file.is_file() and model_file.stat().st_size > 1_000_000
        runtime_ok = _has_python_module("onnxruntime")
        installed = model_ok and runtime_ok
        disk_bytes = (model_file.stat().st_size if model_file.is_file() else 0) + _dir_size_bytes(pkg_dir)
        return PluginStatus(
            id=defn.id,
            name=defn.name,
            description=defn.description,
            binary=defn.binary,
            installed=installed,
            source="appdata" if installed else None,
            resolved_path=str(model_file) if installed else None,
            managed_dir=str(get_managed_models_dir()),
            disk_usage_bytes=disk_bytes,
            approx_size_mb=defn.approx_size_mb,
            can_auto_install=True,
            can_uninstall=model_file.is_file() or pkg_dir.exists(),
            used_by=list(defn.used_by),
            notes=(
                "ONNX model & runtime cached in PyHacks AppData directory."
                if installed
                else f"Not installed (~{defn.approx_size_mb} MB on-demand download)."
            ),
            category="model",
        )

    if plugin_id == "whisper_models":
        wdir = get_whisper_models_dir()
        pkg_dir = get_managed_packages_dir("whisper_models", create=False)
        sizes = list_installed_whisper_sizes()
        disk_bytes = _dir_size_bytes(wdir) + _dir_size_bytes(pkg_dir)
        installed = len(sizes) > 0 and _has_python_module("faster_whisper")
        return PluginStatus(
            id=defn.id,
            name=defn.name,
            description=defn.description,
            binary=defn.binary,
            installed=installed,
            source="appdata" if installed else None,
            resolved_path=f"{wdir} ({', '.join(sizes)})" if installed else None,
            managed_dir=str(wdir),
            disk_usage_bytes=disk_bytes,
            approx_size_mb=defn.approx_size_mb,
            can_auto_install=True,
            can_uninstall=disk_bytes > 0,
            used_by=list(defn.used_by),
            notes=(
                f"Installed Whisper models: {', '.join(sizes)}."
                if installed
                else "Not installed (default 'small' model ~465 MB + runtime downloads on demand)."
            ),
            category="model",
        )

    # Binary-category plugins live under %APPDATA%/PyHacks/bin
    managed_root = get_managed_bin_dir() / plugin_id
    disk_bytes = _dir_size_bytes(managed_root)
    can_uninstall = managed_root.exists() and disk_bytes > 0

    managed_bin = _find_binary_in_dir(managed_root, defn.binary_candidates)
    if managed_bin is not None:
        return PluginStatus(
            id=defn.id,
            name=defn.name,
            description=defn.description,
            binary=defn.binary,
            installed=True,
            source="appdata",
            resolved_path=str(managed_bin),
            managed_dir=str(managed_root),
            disk_usage_bytes=disk_bytes,
            approx_size_mb=defn.approx_size_mb,
            can_auto_install=True,
            can_uninstall=True,
            used_by=list(defn.used_by),
            notes="Installed in PyHacks managed plugin directory.",
            category="binary",
        )

    flat_bin = None
    for name in defn.binary_candidates:
        cand = get_managed_bin_dir() / name
        if cand.is_file():
            flat_bin = cand
            break
    if flat_bin is not None:
        return PluginStatus(
            id=defn.id,
            name=defn.name,
            description=defn.description,
            binary=defn.binary,
            installed=True,
            source="appdata",
            resolved_path=str(flat_bin),
            managed_dir=str(managed_root),
            disk_usage_bytes=flat_bin.stat().st_size,
            approx_size_mb=defn.approx_size_mb,
            can_auto_install=True,
            can_uninstall=True,
            used_by=list(defn.used_by),
            notes="Installed in PyHacks bin folder.",
            category="binary",
        )

    if plugin_id == "libreoffice":
        office = detect_ms_office_com()
        if any(office.values()):
            apps = [k.title() for k, v in office.items() if v]
            return PluginStatus(
                id=defn.id,
                name=defn.name,
                description=defn.description,
                binary=defn.binary,
                installed=True,
                source="office_com",
                resolved_path=f"Windows COM ({', '.join(apps)})",
                managed_dir=str(managed_root),
                disk_usage_bytes=disk_bytes,
                approx_size_mb=defn.approx_size_mb,
                can_auto_install=True,
                can_uninstall=can_uninstall,
                used_by=list(defn.used_by),
                notes=f"Microsoft Office detected ({', '.join(apps)} COM automation ready).",
                category="binary",
            )

    which_path = shutil.which(defn.binary)
    if which_path:
        return PluginStatus(
            id=defn.id,
            name=defn.name,
            description=defn.description,
            binary=defn.binary,
            installed=True,
            source="path",
            resolved_path=which_path,
            managed_dir=str(managed_root),
            disk_usage_bytes=disk_bytes,
            approx_size_mb=defn.approx_size_mb,
            can_auto_install=True,
            can_uninstall=can_uninstall,
            used_by=list(defn.used_by),
            notes="Detected on system PATH.",
            category="binary",
        )

    for sys_path in defn.system_paths:
        if Path(sys_path).is_file():
            return PluginStatus(
                id=defn.id,
                name=defn.name,
                description=defn.description,
                binary=defn.binary,
                installed=True,
                source="system",
                resolved_path=sys_path,
                managed_dir=str(managed_root),
                disk_usage_bytes=disk_bytes,
                approx_size_mb=defn.approx_size_mb,
                can_auto_install=True,
                can_uninstall=can_uninstall,
                used_by=list(defn.used_by),
                notes="Detected in standard Windows installation folder.",
                category="binary",
            )

    return PluginStatus(
        id=defn.id,
        name=defn.name,
        description=defn.description,
        binary=defn.binary,
        installed=False,
        source=None,
        resolved_path=None,
        managed_dir=str(managed_root),
        disk_usage_bytes=disk_bytes,
        approx_size_mb=defn.approx_size_mb,
        can_auto_install=True,
        can_uninstall=can_uninstall,
        used_by=list(defn.used_by),
        notes=f"Not installed (~{defn.approx_size_mb} MB on-demand download).",
        category="binary",
    )


def list_all_plugins() -> list[PluginStatus]:
    return [resolve_plugin_status(pid) for pid in PLUGIN_DEFS]


def resolve_dependency_model(dep: ExternalDependency) -> ExternalDependency:
    if dep.id in PLUGIN_DEFS:
        status = resolve_plugin_status(dep.id)
        return dep.model_copy(
            update={
                "installed": status.installed,
                "source": status.source,
                "resolved_path": status.resolved_path,
                "approx_size_mb": status.approx_size_mb,
                "can_auto_install": status.can_auto_install,
                "install_hint": status.notes,
            }
        )
    found = shutil.which(dep.binary)
    return dep.model_copy(
        update={
            "installed": bool(found),
            "source": "path" if found else None,
            "resolved_path": found,
        }
    )


def get_binary_path(plugin_id: str) -> str | None:
    status = resolve_plugin_status(plugin_id)
    if status.installed and status.source != "office_com":
        return status.resolved_path
    return None


def get_managed_tessdata_dir() -> Path:
    tess_dir = get_managed_bin_dir() / "tesseract" / "tessdata"
    tess_dir.mkdir(parents=True, exist_ok=True)
    return tess_dir


def ensure_tessdata_models(langs: list[str], ctx: JobContext) -> Path:
    tess_dir = get_managed_tessdata_dir()
    tess_exe = get_binary_path("tesseract")
    system_tessdata = Path(tess_exe).parent / "tessdata" if tess_exe else None

    for lang in langs:
        fname = f"{lang}.traineddata"
        managed_file = tess_dir / fname
        if managed_file.is_file() and managed_file.stat().st_size > 10000:
            continue
        if system_tessdata and (system_tessdata / fname).is_file():
            shutil.copy2(system_tessdata / fname, managed_file)
            continue
        url = f"{TESSDATA_FAST_BASE}/{fname}"
        tmp_file = tess_dir / f".{fname}.tmp"
        try:
            _stream_download(url, tmp_file, ctx, f"Tesseract '{lang}' model", 75.0, 95.0)
            os.replace(tmp_file, managed_file)
            ctx.log(f"Installed language model: {fname}", level="success")
        except Exception:
            tmp_file.unlink(missing_ok=True)
            raise
    return tess_dir


def _install_ffmpeg(ctx: JobContext) -> ToolResult:
    dest_dir = get_managed_bin_dir() / "ffmpeg"
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pyhacks_ffmpeg_") as tmp_dir:
        zip_path = Path(tmp_dir) / "ffmpeg.zip"
        _stream_download(FFMPEG_ESSENTIALS_ZIP_URL, zip_path, ctx, "FFmpeg Essentials", 5.0, 75.0)
        ctx.log("Extracting ffmpeg.exe and ffprobe.exe ...")
        ctx.progress(78, 100, "Extracting FFmpeg binaries...", percent=78.0)

        extracted: list[str] = []
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                base = Path(member.filename).name.lower()
                if base in ("ffmpeg.exe", "ffprobe.exe"):
                    out_file = dest_dir / base
                    with zf.open(member) as src, out_file.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
                    extracted.append(str(out_file))

        if not (dest_dir / "ffmpeg.exe").is_file():
            raise RuntimeError("Archive did not contain ffmpeg.exe.")

    summary = f"FFmpeg installed into {dest_dir}"
    ctx.log(summary, level="success")
    return ToolResult(output_paths=extracted, summary=summary)


def _install_tesseract(ctx: JobContext) -> ToolResult:
    dest_dir = get_managed_bin_dir() / "tesseract"
    dest_dir.mkdir(parents=True, exist_ok=True)
    ctx.log("Querying latest UB-Mannheim Windows Tesseract release...")
    ctx.progress(5, 100, "Finding latest Tesseract Windows build...", percent=5.0)

    download_url: str | None = None
    with httpx.Client(follow_redirects=True, timeout=30.0) as client:
        resp = client.get(
            UB_MANNHEIM_RELEASES_API, headers={"Accept": "application/vnd.github+json"}
        )
        resp.raise_for_status()
        for asset in resp.json().get("assets", []):
            name = str(asset.get("name") or "")
            if "w64-setup" in name.lower() and name.lower().endswith(".exe"):
                download_url = asset.get("browser_download_url")
                break

    if not download_url:
        raise RuntimeError("Could not locate Windows x64 Tesseract installer asset.")

    with tempfile.TemporaryDirectory(prefix="pyhacks_tess_") as tmp_dir:
        installer_path = Path(tmp_dir) / "tesseract-setup.exe"
        _stream_download(download_url, installer_path, ctx, "Tesseract OCR", 10.0, 60.0)
        ctx.log(f"Running silent user-space install into {dest_dir} ...")
        ctx.progress(65, 100, "Extracting Tesseract into AppData...", percent=65.0)
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            f'"{installer_path}" /S /D={dest_dir}',
            shell=True,
            capture_output=True,
            text=True,
            creationflags=creation_flags,
        )
        if proc.returncode != 0 or not (dest_dir / "tesseract.exe").is_file():
            raise RuntimeError(f"Silent Tesseract install exited with code {proc.returncode}.")

    ensure_tessdata_models(["eng", "ara"], ctx)
    summary = f"Tesseract OCR (eng + ara) installed into {dest_dir}"
    ctx.log(summary, level="success")
    return ToolResult(output_paths=[str(dest_dir / "tesseract.exe")], summary=summary)


def _install_libreoffice(ctx: JobContext) -> ToolResult:
    dest_dir = get_managed_bin_dir() / "libreoffice"
    dest_dir.mkdir(parents=True, exist_ok=True)
    ctx.log("Finding latest official LibreOffice Windows x64 MSI...")
    ctx.progress(4, 100, "Checking LibreOffice stable versions...", percent=4.0)

    with httpx.Client(follow_redirects=True, timeout=30.0) as client:
        versions = re.findall(r'href="(\d+\.\d+\.\d+)/"', client.get(LIBREOFFICE_DOWNLOAD_INDEX).text)
        if not versions:
            raise RuntimeError("Could not parse LibreOffice versions.")
        latest = sorted(versions, key=lambda v: tuple(int(p) for p in v.split(".")))[-1]
        win_dir_url = f"{LIBREOFFICE_DOWNLOAD_INDEX}{latest}/win/x86_64/"
        msi_matches = re.findall(r'href="(LibreOffice_[\d.]+_Win_x86-64\.msi)"', client.get(win_dir_url).text)
        if not msi_matches:
            raise RuntimeError(f"Could not find Windows x64 MSI under {win_dir_url}.")
        msi_name = msi_matches[0]
        msi_url = f"{win_dir_url}{msi_name}"

    with tempfile.TemporaryDirectory(prefix="pyhacks_lo_") as tmp_dir:
        msi_path = Path(tmp_dir) / msi_name
        _stream_download(msi_url, msi_path, ctx, f"LibreOffice {latest}", 8.0, 70.0)
        ctx.log(f"Unpacking LibreOffice MSI into {dest_dir}...")
        ctx.progress(75, 100, "Unpacking LibreOffice files...", percent=75.0)
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["msiexec", "/a", str(msi_path), "/qn", f"TARGETDIR={dest_dir}"],
            capture_output=True,
            text=True,
            creationflags=creation_flags,
        )
        soffice = _find_binary_in_dir(dest_dir, ("soffice.exe", "soffice.com"))
        if proc.returncode != 0 or soffice is None:
            raise RuntimeError(f"LibreOffice unpack failed (exit code {proc.returncode}).")

    summary = f"LibreOffice {latest} installed into {dest_dir}"
    ctx.log(summary, level="success")
    return ToolResult(output_paths=[str(soffice)], summary=summary)


def _install_rembg_u2net(ctx: JobContext) -> ToolResult:
    _ensure_python_package("rembg_u2net", "onnxruntime", "onnxruntime>=1.20.0", ctx, 4.0, 32.0)

    dest = get_u2net_model_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(".onnx.tmp")
    try:
        _stream_download(REMBG_U2NET_URL, tmp_path, ctx, "u2net ONNX (~176 MB)", 35.0, 95.0)
        os.replace(tmp_path, dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    summary = f"Installed Background Remover model (u2net.onnx) -> {dest}"
    ctx.log(summary, level="success")
    return ToolResult(output_paths=[str(dest)], summary=summary)


def _install_whisper_model(ctx: JobContext, model_size: str = "small") -> ToolResult:
    _ensure_python_package("whisper_models", "faster_whisper", "faster-whisper>=1.1.0", ctx, 4.0, 35.0)
    from faster_whisper.utils import download_model

    allowed = {"tiny", "base", "small", "medium", "large-v3-turbo"}
    size = model_size if model_size in allowed else "small"
    target_dir = get_whisper_models_dir() / size
    target_dir.mkdir(parents=True, exist_ok=True)

    ctx.log(f"Downloading faster-whisper '{size}' CTranslate2 model into {target_dir} ...")
    ctx.progress(38, 100, f"Downloading Whisper '{size}' weights (HuggingFace)...", percent=38.0)
    downloaded_path = download_model(size, output_dir=str(target_dir))
    ctx.progress(95, 100, f"Whisper '{size}' ready.", percent=95.0)

    summary = f"Installed Whisper '{size}' model in {downloaded_path}"
    ctx.log(summary, level="success")
    return ToolResult(output_paths=[str(downloaded_path)], summary=summary)


def install_plugin(plugin_id: str, ctx: JobContext, model_size: str | None = None) -> ToolResult:
    if plugin_id == "ffmpeg":
        return _install_ffmpeg(ctx)
    if plugin_id == "tesseract":
        return _install_tesseract(ctx)
    if plugin_id == "libreoffice":
        return _install_libreoffice(ctx)
    if plugin_id == "rembg_u2net":
        return _install_rembg_u2net(ctx)
    if plugin_id == "whisper_models":
        return _install_whisper_model(ctx, model_size=model_size or "small")
    raise ValueError(f"Unknown plugin: {plugin_id}")


def uninstall_plugin(plugin_id: str) -> PluginStatus:
    if plugin_id not in PLUGIN_DEFS:
        raise ValueError(f"Unknown plugin: {plugin_id}")

    if plugin_id == "rembg_u2net":
        model_file = get_u2net_model_path()
        model_file.unlink(missing_ok=True)
        pkg_dir = get_managed_packages_dir("rembg_u2net", create=False)
        if pkg_dir.exists():
            shutil.rmtree(pkg_dir, ignore_errors=True)
        return resolve_plugin_status(plugin_id)

    if plugin_id == "whisper_models":
        wdir = get_whisper_models_dir()
        if wdir.exists():
            shutil.rmtree(wdir)
        pkg_dir = get_managed_packages_dir("whisper_models", create=False)
        if pkg_dir.exists():
            shutil.rmtree(pkg_dir, ignore_errors=True)
        return resolve_plugin_status(plugin_id)

    managed_root = get_managed_bin_dir() / plugin_id
    if managed_root.exists():
        shutil.rmtree(managed_root)

    for name in PLUGIN_DEFS[plugin_id].binary_candidates:
        flat = get_managed_bin_dir() / name
        if flat.is_file():
            flat.unlink(missing_ok=True)

    return resolve_plugin_status(plugin_id)
