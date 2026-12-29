# Open the release Tauri Windows app with FPA_ROOT pointed at this checkout.
# Prefer a staged local release; fall back to the last Tauri build output.
# -Quiet: no console status / API wait (used by Desktop / Start Menu shortcuts).
param(
  [switch]$Quiet
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

$Candidates = @(
  (Join-Path $Root "releases\latest\Focal Point Aligner.exe"),
  (Join-Path $Root "src-tauri\target\release\Focal Point Aligner.exe"),
  (Join-Path $Root "src-tauri\target\release\focal-point-aligner.exe")
)

# Also accept any NSIS-built exe name under bundle\nsis (installer itself is not the app).
$ReleaseExe = $null
foreach ($c in $Candidates) {
  if (Test-Path $c) {
    $ReleaseExe = $c
    break
  }
}

if (-not $ReleaseExe) {
  Write-Error @"
App exe not found.
Build a local release: .\scripts\release.ps1
Or build only: .\scripts\build_windows.ps1
Then install the NSIS package, or run the exe from src-tauri\target\release\
"@
}

$VenvPython = Join-Path $Root "venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
  Write-Error "Missing $VenvPython. Create the venv and install requirements.txt"
}

# The app itself stops an engine left over from this checkout and leaves other copies' engines alone. It
# writes the port of its own engine (8765, or a free one when that is taken) to the log.
$log = Join-Path $Root "fpa-api.log"
function Get-EngineStarts {
  if (-not (Test-Path $log)) { return @() }
  return @(Select-String -Path $log -Pattern '^--- Starting API .* on port (\d+) ---')
}
$startsBefore = @(Get-EngineStarts).Count

$env:FPA_ROOT = $Root
if (-not $Quiet) {
  Write-Host "Opening $ReleaseExe"
  Write-Host "FPA_ROOT=$($env:FPA_ROOT)"
}

# Start-Process inherits this session env (including FPA_ROOT).
$app = Start-Process -FilePath $ReleaseExe -PassThru -WorkingDirectory $Root

if ($Quiet) {
  return
}

$deadline = (Get-Date).AddSeconds(20)
$ready = $false
$port = $null
do {
  Start-Sleep -Milliseconds 500
  $starts = @(Get-EngineStarts)
  if ($starts.Count -le $startsBefore) { continue }
  $port = $starts[-1].Matches[0].Groups[1].Value
  try {
    $null = Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 "http://127.0.0.1:$port/health"
    $ready = $true
  } catch {}
} while (-not $ready -and (Get-Date) -lt $deadline)

if ($ready) {
  Write-Host "API ready on http://127.0.0.1:$port"
} else {
  Write-Warning "API did not become ready. Check $log"
  if (Test-Path $log) {
    Write-Host "---- last log lines ----"
    Get-Content $log -Tail 40
  }
  if ($app -and -not $app.HasExited) {
    Write-Warning "App process is running (pid $($app.Id)) but the UI may show a connection error until the API starts."
  }
}
