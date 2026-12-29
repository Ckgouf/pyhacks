<#
.SYNOPSIS
    Stages a slim, self-contained Windows Embeddable Python 3.13.7 + FastAPI backend into
    src-tauri/resources/backend/ for a true 1-click standalone Tauri installer.
    Heavy AI runtimes (onnxruntime, faster-whisper) install on-demand into %APPDATA%\PyHacks\packages.
#>
$ErrorActionPreference = "Stop"

$repoRoot   = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$backendDir = Join-Path $repoRoot "backend"
$venvPy     = Join-Path $backendDir ".venv\Scripts\python.exe"
$stageRoot  = Join-Path $repoRoot "src-tauri\resources\backend"
$pyStage    = Join-Path $stageRoot "python"
$siteStage  = Join-Path $pyStage "Lib\site-packages"

$pyVersion  = "3.13.7"
$embedUrl   = "https://www.python.org/ftp/python/$pyVersion/python-$pyVersion-embed-amd64.zip"
$cacheDir   = Join-Path $env:TEMP "pyhacks-build-cache"
$embedZip   = Join-Path $cacheDir "python-$pyVersion-embed-amd64.zip"

$hostPipPy = if (Test-Path $venvPy) { $venvPy } else { "python" }

New-Item -ItemType Directory -Force -Path $cacheDir | Out-Null
if (-not (Test-Path $embedZip)) {
    Write-Host "Downloading official Windows Embeddable Python $pyVersion..."
    Invoke-WebRequest -Uri $embedUrl -OutFile $embedZip -UseBasicParsing
} else {
    Write-Host "Using cached Embeddable Python $pyVersion at $embedZip"
}

if (Test-Path $stageRoot) {
    Write-Host "Cleaning previous staging directory..."
    Remove-Item -Recurse -Force $stageRoot
}
New-Item -ItemType Directory -Force -Path $siteStage | Out-Null

Write-Host "Extracting Embeddable Python $pyVersion..."
Expand-Archive -Path $embedZip -DestinationPath $pyStage -Force

# Configure python313._pth so embedded Python loads Lib\site-packages and backend\app
$pthFile = Join-Path $pyStage "python313._pth"
@(
    "python313.zip"
    "."
    ".."
    "Lib\site-packages"
    "import site"
) | Set-Content -Path $pthFile -Encoding ASCII

# Exclude dev/test tools and heavy on-demand AI runtimes (onnxruntime, faster-whisper);
# include pip (~2.5 MB compressed) so on-demand AI runtimes install cleanly on any PC.
$prodReqs = Join-Path $cacheDir "requirements-standalone.txt"
$lines = Get-Content (Join-Path $backendDir "requirements.txt") | Where-Object {
    $trimmed = $_.Trim()
    $trimmed -ne "" -and
    $trimmed -notmatch "^#" -and
    $trimmed -notmatch "^pytest\b" -and
    $trimmed -notmatch "^pandas\b" -and
    $trimmed -notmatch "^onnxruntime\b" -and
    $trimmed -notmatch "^faster-whisper\b"
}
@($lines; "pip>=24.0") | Set-Content -Path $prodReqs -Encoding UTF8

Write-Host "Installing slim standalone Python packages into Lib\site-packages..."
& $hostPipPy -m pip install --no-compile --upgrade --target $siteStage -r $prodReqs
if ($LASTEXITCODE -ne 0) {
    throw "pip install --target failed with exit code $LASTEXITCODE"
}

# Strip caches, type stubs, C headers, static libs, test suites, and unused PyMuPDF LLM/ONNX extras
# (onnxruntime is installed on-demand into %APPDATA%\PyHacks\packages when Background Remover is installed)
Write-Host "Trimming caches, stubs, headers, test dirs, and on-demand ONNX extras..."
foreach ($extra in @("onnxruntime", "pymupdf_layout", "pymupdf4llm")) {
    Get-ChildItem -Path $siteStage -Filter "$extra*" -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}
$pruneDirs = @("__pycache__", "tests", "test", "testing", "docs", "doc", "examples")
foreach ($dirName in $pruneDirs) {
    Get-ChildItem -Path $siteStage -Recurse -Directory -Filter $dirName -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch "\\pip\\" } |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}
Get-ChildItem -Path $siteStage -Recurse -File -Include "*.pyc","*.pyo","*.pdb","*.pyi","*.h","*.hpp","*.c","*.cpp","*.lib" -ErrorAction SilentlyContinue |
    Remove-Item -Force -ErrorAction SilentlyContinue

Write-Host "Copying FastAPI backend source..."
Copy-Item -Force (Join-Path $backendDir "run_server.py") (Join-Path $stageRoot "run_server.py")
& robocopy (Join-Path $backendDir "app") (Join-Path $stageRoot "app") /E /NFL /NDL /NJH /NJS /NC /NS `
    /XD "__pycache__" /XF "*.pyc" "*.pyo" | Out-Null
if ($LASTEXITCODE -ge 8) {
    throw "robocopy backend/app failed with exit code $LASTEXITCODE"
}

# Smoke-verify the staged standalone Python with completely isolated environment
Write-Host "Verifying slim standalone Python imports all 51 tools + pip..."
$env:PYTHONNOUSERSITE = "1"
$pyExe = Join-Path $pyStage "python.exe"
$pipVer = & $pyExe -m pip --version
if ($LASTEXITCODE -ne 0) {
    throw "Bundled pip check failed!"
}
Write-Host "BUNDLED_PIP=$pipVer"

$verifyCode = @"
import sys
sys.path.insert(0, r'$stageRoot')
import fitz, PIL, cv2, openpyxl, cryptography, send2trash
from app.main import app
from app.registry import registry
tools = registry.list_tools()
print(f'STANDALONE_VERIFY_OK: tools={len(tools)} py={sys.version.split()[0]}')
assert len(tools) == 51, f'Expected 51 tools, got {len(tools)}'
"@
$verifyOut = & $pyExe -c $verifyCode
if ($LASTEXITCODE -ne 0) {
    throw "Standalone Python import verification failed!"
}
Write-Host $verifyOut

$stageBytes = (Get-ChildItem $stageRoot -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("STAGED_BACKEND_MB=" + [math]::Round($stageBytes / 1MB, 1))
