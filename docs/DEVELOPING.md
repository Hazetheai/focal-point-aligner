# Developing Focal Point Aligner

For people who build or change the app. To use it, read the [readme](../README.md).

The GUI is a **React + FastAPI** app with light/dark theme. An unsigned **Tauri** desktop shell (macOS `.app` / Windows NSIS) embeds the web UI and starts the Python API from this project’s `./venv`.

End-user docs ship with the app (**Help** menu / in-app Help button). Source: [`docs/user/`](user/).

## Prerequisites

| | Dev (`npm run dev`) | Desktop build |
|-|---------------------|---------------|
| Node.js 20.19+ or 22.12+ | yes | yes |
| Python 3.10+ | yes | yes |
| Rust / Cargo | — | yes |
| ffmpeg on `PATH` | for video | for video |
| macOS | Xcode CLT recommended | same |
| Windows | — | MSVC Build Tools + WebView2 |

Video: `brew install ffmpeg` (macOS) or `winget install Gyan.FFmpeg` (Windows).

## Run (development)

From the repo root (macOS, Linux, or Windows):

```bash
npm run dev
```

Creates `./venv` if needed, installs deps, starts the API on **8765**, Vite on **5173**, and opens the browser. Stop with Ctrl+C.

`npm run dev` is cross-platform: Unix uses `scripts/dev.sh`, **native Windows PowerShell** uses `scripts/dev.ps1` (no WSL required).

**Windows (PowerShell)** — after installing Node 22.12+ and Python 3.10+ with “Add to PATH”:

```powershell
cd focal-point-aligner
npm install
npm --prefix web install
npm run dev
# or: .\scripts\dev.ps1
```

## Desktop app (unsigned Tauri)

The desktop shell still needs **this checkout + `./venv`**. Set `FPA_ROOT` (and optionally `FPA_PYTHON`) if you move the app away from the repo. Use the open helpers below — they set `FPA_ROOT` for you.

### macOS

```bash
./build_macos.sh          # or: npm run build
./scripts/open-app.sh     # sets FPA_ROOT and opens the .app
```

Output: `src-tauri/target/release/bundle/macos/Focal Point Aligner.app`

- **Unsigned:** if macOS blocks the first launch, allow it in System Settings → **Privacy & Security** → **Open Anyway** (Gatekeeper).
- Dev window without a full release build: `npm run desktop`.

#### Share a ready-made app (no repo, Python or Homebrew for the recipient)

```bash
uv python install 3.13    # once: a Python that works from any folder
./scripts/pack_macos_portable.sh
```

Creates `releases/FocalPointAligner-mac-vX.Y.Z/` and a matching `.zip`: the `.app`, a `README.txt`, `Samples/`, the licence and the licence texts. The app carries the Python code and a Python with the dependencies in `Contents/Resources/app`.

- For Apple silicon and macOS 15 or newer: OpenCV's packages for older versions contain GPL parts ([THIRD_PARTY.md](../THIRD_PARTY.md)). The script stops when such a part, a path of this computer or something for a newer macOS gets in.
- Nothing is written into the app, or macOS would call it damaged. Settings (`config.json`, `phone_imports.json`), sorting models, the HEIC reader and the engine's log (`fpa-api.log`) go to `~/Library/Application Support/com.ceangailte.focalpointaligner`.
- It has an ad-hoc signature and is not notarised: a downloaded copy has to be allowed in System Settings once, as its `README.txt` says.
- `PIP_CONSTRAINT=<file>` pins the packages, for example to the versions in the Windows zip.
- ffmpeg and the HEIC reader are left out, as on Windows. `add-heic.sh` inside the app gets the reader.

### Windows

```powershell
.\scripts\build_windows.ps1
.\scripts\open-app.ps1
```

Output: NSIS installer under `src-tauri\target\release\bundle\nsis\`.

- **Unsigned:** SmartScreen may warn on first run.
- Requires [MSVC Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/), WebView2 (usually preinstalled on Windows 10/11), and Rust.
- Stage NSIS into `releases\`: `.\scripts\release.ps1`
- Desktop / Start-menu shortcuts that launch this checkout: `.\scripts\create-shortcuts.ps1` (re-run after moving the repo).
- Same features as on the Mac: **Add folders** uses Explorer's folder picker (several folders at once), *Work in place* sends originals to the **Recycle Bin**, Dropbox *online-only* files are detected, and Montage is found in `~/Dev/montage` or `C:\Dev\montage`. JSON files are read and written as UTF-8, so names like `Café.jpg` match between the Mac, the PC and the phone.

#### Share a standalone zip (no git / npm for the recipient)

For handing the app to someone on Windows (no paid signing cert needed — SmartScreen may still warn once):

```powershell
.\scripts\pack_windows_portable.ps1
```

Creates `releases\FocalPointAligner-portable-vX.Y.Z\` and a matching `.zip` that includes:

- the Tauri `.exe`
- the Python API + core modules
- `python\`: a copy of this computer's Python (it has to come from python.org) with the dependencies, so the other computer needs no Python
- `Samples\` (made by `scripts/make_help_demo.py --samples`), the licence and the licence texts

They unzip, double-click **Start.bat**, and run. Clips still need **ffmpeg**, which is left out because of its licence; the app says so and where to get it. The HEIC reader is left out for the same reason (its Windows build holds x265, GPLv2): **Add HEIC photos.bat** in the folder gets it, or pack with `-WithHeic`. Build this pack **on Windows** (native PowerShell), not under WSL.

There is no PyQt / PyInstaller app path anymore.

## How it works

1. **Sets** (start screen) — choose a **working directory**; it holds every export and all focal data (`<workdir>/.fpa/sets/<set>/`), and **originals are never changed** (unless you switch the working directory to **Work in place**, below). **Add folders** from anywhere (multi-select, "Subfolders as sets", drag-drop in the desktop app), **Add from URLs** (downloads into the working directory), **Tools** (Merge sets, Fix extensions). Open a set, or **Work through** the unfinished ones.
2. **Original** — click/drag the focal point; wheel resizes the crop; **Enter** saves+advances; **X** / **Shift+middle-click** discards; **D** duplicates; **T** tags (Montage `montage.json`). Videos: timeline with work / in / out; **Shift+click** adds a keyframe; click a marker for its ease; **Del** clears all keyframes.
3. **Preview** — the exported result: pan/zoom fine-tune; Flip X / Flip Y; overlay the previous/next picture; Compare (**C**) + Commit (**Enter**). Videos: **Play** / **Space**, Keyframes popover.
4. **Arrange** — Original/Aligned thumbnails; Reverse; slots **0–6**; AutoArrange Color / Depth / Lead / Faces; drag to reorder; restore discarded pictures.
5. **Framing** per picture (set default too; **F** toggles): **Fill** covers the frame (JPEG / MP4); **Place** keeps the whole picture anywhere on a transparent canvas, with Fit / Fill size / 1:1 / Center, snapping and **Trim** (**K**) (PNG / HAP Alpha `.mov`).
6. **E** / Export writes `{idx:04d}.jpg|png|mp4|mov` into `<workdir>/<set>_aligned` in Arrange order (ffmpeg for video); pictures without a focal point are left out. With **Work in place** it replaces the files in the set's own folder instead, renamed `0000_name.ext` in order (see below); the export window can switch for one export. **Esc** / Done returns to the sets (or the next set when working through).

**Help** (header button / Help menu): plain-language guide with annotated screenshots, **Check setup** (`GET /diagnostics`) on the troubleshooting page, help levels (High explains every button on hover, Medium = normal tooltips, Low = name only after a pause) and an on-screen tour of each screen.

Supported stills: `.jpg` `.jpeg` `.png` `.bmp` `.webp` `.tiff`. Videos: `.mp4` `.mov` `.m4v` `.webm` `.hap`.

## Keyboard

| Key | Action |
|-----|--------|
| Enter | Original: save+next · Preview: commit draft |
| Space | Original: skip · Preview video: play/pause |
| ← → | Navigate (Preview can Wrap) |
| X / Shift+middle click | Discard |
| D | Duplicate (Original) |
| T | Tag input (Original) / Tags popover (Arrange) |
| F | Fill ↔ Place (Original, Preview) |
| K | Trim tool (Original, Place) |
| Del | Clear focal (images) / clear all keyframes (videos) |
| H / G / I | Home / Grid / Mask |
| C | Compare (Preview) |
| `<` `>` | Overlay neighbor (Preview) |
| 0–6 | Arrange slots |
| P / O / A | Preview / Orient / Arrange |
| R / E / Esc | Reset / Export / Opener |

Hotkeys are tab-scoped. Discard / Del / Reset are marked as destructive in the hotkey bar.

## Working directory, downloads, tools

- **Working directory** — sets are its media subfolders plus folders added from elsewhere (`fpa_project.json`); state in `.fpa/sets/<set>/`, exports in `<set>_aligned/`. A set is done when its `_aligned` folder holds a whole export.
- **Separate copies / Work in place** — a switch per working directory (`fpa_project.json` `mode`). *Work in place* is for tidying an archive: export replaces each set's media in its own folder with the aligned version, renamed `{i:04d}_{original name}` in Arrange order (items without a focal keep their pixels and are only renamed); replaced originals and discarded files go to the Trash (`send2trash`). Renders are staged in `.fpa_in_place/` first, tags follow the new names, a re-export renumbers instead of stacking prefixes. In place, **Fix extensions** covers every set.
- **Add from URLs** downloads pasted URLs, a `.txt` list, or a folder of lists into the working directory as new sets. List file names follow a pattern (default `image_urls--{name}` → set `name`); the folder template takes `{name}`, `{n}`, `{nn}`, `{stem}`. Saved file types come from the file contents.
- **Merge sets** copies sets into one new set (nothing deleted). **Fix extensions** renames mismatched files in sets inside the working directory and keeps their focal points and tags.
- The legacy `/batch*` API and the CLI still work on plain folders.

## CLI

```bash
./focalpoint init --input /path/to/images --output /path/to/output
# or: ./venv/bin/python cli.py …
```

Windows: `venv\Scripts\python cli.py init --input C:\path\to\images --output C:\path\to\output`

## Tests

```bash
./venv/bin/python -m pytest tests/ -v
```

## Layout

| Path | Role |
|------|------|
| `scripts/dev.sh` | Dev launcher (`npm run dev`) |
| `scripts/open-app.sh` | Open latest local macOS release `.app` with `FPA_ROOT` |
| `scripts/open-app.ps1` | Open latest Windows release exe with `FPA_ROOT` |
| `scripts/release.sh` | Local unsigned macOS release into `releases/` |
| `scripts/release.ps1` | Local unsigned Windows NSIS copy into `releases/` |
| `build_macos.sh` | Unsigned Tauri macOS build |
| `scripts/build_windows.ps1` | Unsigned Tauri Windows NSIS build |
| `scripts/pack_windows_portable.ps1` / `scripts/pack_macos_portable.sh` | Ready-made zip for another Windows computer / Mac |
| `docs/user/` | End-user Help guides + screenshots in `img/` (bundled with the app) |
| `scripts/make_help_demo.py` / `scripts/capture_help_screens.mjs` | Demo working directory + Help screenshots |
| `api/app.py` | FastAPI |
| `web/` | React UI |
| `web/src/Help.jsx` | In-app Help viewer (Guide / Developer, Check setup) |
| `web/src/HelpTips.jsx` / `web/src/Tour.jsx` | Help-level tooltips / on-screen tour |
| `web/src/Opener.jsx` / `web/src/Aligner.jsx` | Sets screen / Original · Preview · Arrange |
| `web/src/theme.js` | Light / dark / system theme preference |
| `aligner_core.py` | Crop / state / export / video keyframes |
| `arrange_auto.py` | AutoArrange |
| `import_download.py` | URL download + list naming patterns |
| `batch.py` | Batch / merge / move |
| `project.py` | Working directory and sets |
| `tags.py` | Montage tags (`montage.json`) |
| `provenance.py` | `written_by` / `written_at`, relative + `dropbox://` paths, the tools' registry in Check setup |
| `focal_merge.py` | Merge a `focal_points.json` another program changed (DepthSeg, a second window) |
| `file_versions.py` | Format versions of shared files: a newer minor is kept, another major version is read but never written over (the set shows **Read-only**) |
| `interop_registry.py` | Vendored copy of the shared tools' registry (keep unchanged) |
| `cli.py` | CLI |
| `scripts/license_texts.py` | Licence texts of the web packages and Rust crates, for the ready-made downloads |
| `src-tauri/` | Tauri 2 shell (macOS + Windows) |

## Local desktop releases

Unsigned builds stay on this machine (no GitHub/Apple/Microsoft publish):

**macOS**

```bash
./scripts/install-git-hooks.sh   # once
git checkout release && git merge main   # builds into releases/
# or: ./scripts/release.sh --bump patch
./scripts/open-app.sh
```

**Windows**

```powershell
.\scripts\release.ps1
.\scripts\open-app.ps1
```

Details: [`LOCAL_RELEASES.md`](LOCAL_RELEASES.md).

Agent notes: [`AGENTS.md`](../AGENTS.md). Legacy Windows notes redirected from [`WINDOWS_SETUP.md`](../WINDOWS_SETUP.md).

## License

MIT, see [`LICENSE`](../LICENSE). Parts made by others: [`THIRD_PARTY.md`](../THIRD_PARTY.md); add a line there with every new dependency.

`tests/contracts/` is a copy of the file contracts shared with the other tools. Its samples are cleaned of home folders and show titles: `tests/test_public.py` fails when a new copy brings them back.
