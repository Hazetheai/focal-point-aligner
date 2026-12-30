# Assemble a portable Windows folder + zip that another machine can unzip and run
# without cloning the repo. Must run on Windows (native PowerShell, not WSL).
#
# Layout (self-contained):
#   FocalPointAligner-portable-vX.Y.Z/
#     Focal Point Aligner.exe   (+ any sibling .dll / resources from the Tauri build)
#     Start.bat                 (double-click this)
#     README.txt
#     aligner_core.py, api/, ...  (Python app)
#     python\                   (this computer's Python, copied, with requirements.txt installed)
#     Samples\                  (made-up pictures and a clip to try it with)
#     LICENSE, THIRD_PARTY.md, THIRD_PARTY_LICENSES.txt
#
# Usage:
#   .\scripts\pack_windows_portable.ps1
#   .\scripts\pack_windows_portable.ps1 -SkipBuild   # reuse existing Tauri release exe
#   .\scripts\pack_windows_portable.ps1 -WithHeic    # also the HEIC reader: its Windows build is GPLv2 (THIRD_PARTY.md)
#
# The Python is copied, not a venv: a venv only works on a computer that has Python in the same place.
# It has to come from python.org (the Store's Python cannot be copied).
param(
  [switch]$SkipBuild,
  [switch]$WithHeic
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

$Version = (Get-Content (Join-Path $Root "package.json") -Raw | ConvertFrom-Json).version
if (-not $Version) {
  Write-Error "Could not read version from package.json"
}

if (-not $SkipBuild) {
  & (Join-Path $Root "scripts\build_windows.ps1")
}

$ReleaseDir = Join-Path $Root "src-tauri\target\release"
$ExeName = "Focal Point Aligner.exe"
$ExePath = Join-Path $ReleaseDir "focal-point-aligner.exe"   # what cargo calls it (the name in Cargo.toml)
if (-not (Test-Path $ExePath)) {
  Write-Error "Missing $ExePath - build first with .\scripts\build_windows.ps1"
}

# A program built without scripts\build_windows.ps1 holds this computer's user name
$Inside = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($ExePath))
if ($Inside.Contains($env:USERPROFILE)) {
  Write-Error "$ExePath holds paths of this computer ($env:USERPROFILE). Build it with .\scripts\build_windows.ps1"
}

$PortableName = "FocalPointAligner-portable-v$Version"
$OutRoot = Join-Path $Root "releases"
$Dest = Join-Path $OutRoot $PortableName
$ZipPath = Join-Path $OutRoot "$PortableName.zip"

Write-Host "Assembling portable package -> $Dest"

if (Test-Path $Dest) {
  Remove-Item -Recurse -Force $Dest
}
New-Item -ItemType Directory -Force -Path $Dest | Out-Null

# Tauri binary + native deps sitting next to it
Copy-Item -Force $ExePath (Join-Path $Dest $ExeName)
Get-ChildItem -Path $ReleaseDir -Filter "*.dll" -File -ErrorAction SilentlyContinue |
  ForEach-Object { Copy-Item -Force $_.FullName $Dest }
foreach ($extra in @("resources", "WebView2Loader.dll")) {
  $p = Join-Path $ReleaseDir $extra
  if (Test-Path $p) {
    Copy-Item -Recurse -Force $p $Dest
  }
}

# Python runtime sources (API + core). Keep this list tight - no tests / web / tauri.
$PyFiles = @(
  "aligner_core.py",
  "arrange_auto.py",
  "batch.py",
  "tags.py",
  "data_files.py",
  "project.py",
  "phone_import.py",
  "montage_home.py",
  "montage_link.py",
  "provenance.py",
  "focal_merge.py",
  "in_place.py",
  "file_versions.py",
  "interop_registry.py",
  "import_download.py",
  "cli.py",
  "__init__.py",
  "requirements.txt",
  "LICENSE",
  "THIRD_PARTY.md",
  "package.json"   # the version (Check setup, written_by in the files the app writes)
)
foreach ($f in $PyFiles) {
  $src = Join-Path $Root $f
  if (Test-Path $src) {
    Copy-Item -Force $src $Dest
  }
}
Copy-Item -Recurse -Force (Join-Path $Root "api") (Join-Path $Dest "api")

# User docs (Help falls back to checkout path; also useful as plain files)
$DocsDest = Join-Path $Dest "docs\user"
New-Item -ItemType Directory -Force -Path $DocsDest | Out-Null
Copy-Item -Force (Join-Path $Root "docs\user\*.md") $DocsDest

# Python itself: copied from the one .\venv was made with, without what the app never uses
$VenvPython = Join-Path $Root "venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
  Write-Error "No .\venv. Create it first: python -m venv venv, then .\venv\Scripts\pip install -r requirements.txt"
}
$Base = & $VenvPython -c "import sys; print(sys.base_prefix)"
$PyTag = & $VenvPython -c "import sys; print('python%d%d' % sys.version_info[:2])"
foreach ($need in @("python.exe", "$PyTag.dll", "LICENSE.txt", "Lib\os.py", "DLLs")) {
  if (-not (Test-Path (Join-Path $Base $need))) {
    Write-Error "The Python in $Base cannot be copied ($need is missing). Make .\venv with Python from python.org."
  }
}
$DestPy = Join-Path $Dest "python"
$DestPython = Join-Path $DestPy "python.exe"
New-Item -ItemType Directory -Force -Path $DestPy | Out-Null
Write-Host "Copying Python from $Base..."
foreach ($f in @("python.exe", "python3.dll", "$PyTag.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt")) {
  Copy-Item -Force (Join-Path $Base $f) $DestPy
}
robocopy (Join-Path $Base "DLLs") (Join-Path $DestPy "DLLs") /E /NFL /NDL /NJH /NJS /NP `
  /XF "_test*" "_ctypes_test*" "_tkinter*" "tcl*" "tk*" "*.ico" "*.cat" | Out-Null
if ($LASTEXITCODE -ge 8) { Write-Error "Could not copy Python's DLLs" }
robocopy (Join-Path $Base "Lib") (Join-Path $DestPy "Lib") /E /NFL /NDL /NJH /NJS /NP `
  /XD "site-packages" "test" "idlelib" "tkinter" "turtledemo" "ensurepip" "__pycache__" | Out-Null
if ($LASTEXITCODE -ge 8) { Write-Error "Could not copy Python's Lib" }
# With this file Python looks nowhere else: not in the registry, PYTHONPATH or the user's own packages.
Set-Content -Path (Join-Path $DestPy "$PyTag._pth") -Encoding ASCII -Value @("Lib", "DLLs", "Lib\site-packages", "..")

Write-Host "Installing requirements (this can take a few minutes)..."
$Req = Join-Path $Dest "requirements.txt"
if (-not $WithHeic) {
  Set-Content -Path $Req -Encoding ASCII -Value (Get-Content $Req | Where-Object { $_ -notmatch "^pillow-heif" })
}
$Site = Join-Path $DestPy "Lib\site-packages"
& $VenvPython -m pip install --disable-pip-version-check --no-warn-conflicts --target $Site -r $Req pip
if ($LASTEXITCODE -ne 0) { Write-Error "pip could not install the requirements" }
if (Test-Path (Join-Path $Site "bin")) { Remove-Item -Recurse -Force (Join-Path $Site "bin") }
& $DestPython -c "import api.app"
if ($LASTEXITCODE -ne 0) { Write-Error "The copied Python cannot load the app" }
Get-ChildItem -Path $Dest -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

# Licence texts of what is inside the .exe (Python's packages carry theirs in python\Lib\site-packages)
& $VenvPython (Join-Path $Root "scripts\license_texts.py") (Join-Path $Dest "THIRD_PARTY_LICENSES.txt")
if ($LASTEXITCODE -ne 0) { Write-Error "Could not collect the licence texts" }

# Made-up pictures to try it with
& $VenvPython (Join-Path $Root "scripts\make_help_demo.py") --samples (Join-Path $Dest "Samples\Balloons")
if ($LASTEXITCODE -ne 0) { Write-Error "Could not make the samples" }

if (-not $WithHeic) {
  # The version the app was tried with here, and from pypi.org whatever this person's pip settings say
  $HeicVersion = & $VenvPython -c "from importlib.metadata import version; print(version('pillow-heif'))"
  if ($LASTEXITCODE -ne 0) { Write-Error "No pillow-heif in .\venv: .\venv\Scripts\pip install -r requirements.txt" }
  $HeicBat = @"
@echo off
cd /d "%~dp0"
echo This gets the reader for iPhone photos in the HEIC format (pillow-heif) from pypi.org.
echo.
"python\python.exe" -m pip --isolated install --disable-pip-version-check --index-url https://pypi.org/simple/ --only-binary :all: "pillow-heif==$HeicVersion"
echo.
echo Close this window, then close Focal Point Aligner and open it again.
if not "%1"=="nopause" pause
"@
  Set-Content -Path (Join-Path $Dest "Add HEIC photos.bat") -Value $HeicBat -Encoding ASCII
}

# Double-click launcher (sets working directory so discovery finds aligner_core.py + venv)
$StartBat = @"
@echo off
cd /d "%~dp0"
start "" "%~dp0$ExeName"
"@
Set-Content -Path (Join-Path $Dest "Start.bat") -Value $StartBat -Encoding ASCII

$HeicNote = if ($WithHeic) { "" } else { @"

iPhone photos in the HEIC format
  Double-click "Add HEIC photos.bat" once (needs the internet), then open the app again.
  The reader isn't in this folder because it has another licence (see THIRD_PARTY.md).

"@ }
$Readme = @"
Focal Point Aligner $Version for Windows (beta)
================================================

1. Unzip the whole folder to a place of your own, such as Documents. Not "Program Files": the app
   writes its settings into this folder.
2. Double-click Start.bat (or "Focal Point Aligner.exe").
3. Windows may say "Windows protected your PC", because the app isn't signed:
   More info -> Run anyway.
4. Choose an empty folder as working directory, press Add folders and choose Samples\Balloons.
   Click the balloon in each picture, then Export.

You don't need Python or anything else to start.

Clips need ffmpeg (free, not in this folder)
  Open Terminal, type   winget install Gyan.FFmpeg   and press Enter. Then open the app again.
  Without winget: https://ffmpeg.org/download.html (a full build, its bin folder in the PATH).
$HeicNote
If something doesn't work
  Help -> Something not working? -> Check setup says what is missing.
  An empty window: install Microsoft's WebView2 Runtime (https://aka.ms/webview2).
  Depth sorting needs Microsoft's Visual C++ runtime (https://aka.ms/vs/17/release/vc_redist.x64.exe).
  Depth and Faces sorting download their models on first use.

This is a beta. It comes as it is, with no promise of support.
Licence: MIT (LICENSE). Parts made by others: THIRD_PARTY.md.
"@
Set-Content -Path (Join-Path $Dest "README.txt") -Value $Readme -Encoding UTF8

# Zip
if (Test-Path $ZipPath) {
  Remove-Item -Force $ZipPath
}
Write-Host "Zipping -> $ZipPath"
& $VenvPython -c "import shutil, sys; shutil.make_archive(sys.argv[1], 'zip', sys.argv[2], sys.argv[3])" (Join-Path $OutRoot $PortableName) $OutRoot $PortableName
if ($LASTEXITCODE -ne 0) { Write-Error "Could not make the zip" }

$LatestDir = Join-Path $OutRoot "latest-portable"
if (Test-Path $LatestDir) {
  Remove-Item -Recurse -Force $LatestDir
}
New-Item -ItemType Directory -Force -Path $LatestDir | Out-Null
Copy-Item -Force $ZipPath (Join-Path $LatestDir "$PortableName.zip")

Write-Host ""
Write-Host "Portable folder: $Dest"
Write-Host "Zip to share:    $ZipPath"
Write-Host "Whoever gets the zip unzips it and runs Start.bat. No Python, Node or Rust needed."
