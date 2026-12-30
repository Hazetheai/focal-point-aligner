# Windows / cross-platform setup

Use **native Windows PowerShell** (not WSL) for both `npm run dev` and the Tauri NSIS / portable builds. Full details: **[docs/DEVELOPING.md](docs/DEVELOPING.md)**.

## Quick start (dev UI)

1. Install **Git**, **Node.js 22.12+**, **Python 3.10+** (check “Add python.exe to PATH”), and **ffmpeg** on PATH for video.
2. Clone the repo, open PowerShell in the repo root.
3. `npm install` then `npm run dev` (runs `scripts/dev.ps1`).

## Desktop (unsigned NSIS)

Also need **Rust**, **MSVC Build Tools** (C++ workload), and **WebView2** (usually already on Win10/11).

```powershell
.\scripts\build_windows.ps1
.\scripts\open-app.ps1
```

## Standalone zip for a collaborator

No signing license required. The pack includes the exe, the Python sources and Python itself, so they need no git, npm, Python or Rust.

```powershell
.\scripts\pack_windows_portable.ps1
```

Send them `releases\FocalPointAligner-portable-v*.zip`. They unzip → **Start.bat**. SmartScreen: More info → Run anyway. For video: `winget install Gyan.FFmpeg`.

End-user Help: [`docs/user/`](docs/user/).
