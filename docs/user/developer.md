# For developers

Technical notes for running, building and extending the app. Day-to-day use is covered in the **Guide** tab.

## Stack

React (Vite) front end, FastAPI back end (`api/app.py`, port **8765**, or a free one in the desktop app when that is taken), optional Tauri desktop shell that embeds the UI and starts the API from the project venv. Core logic is UI-free Python: `aligner_core.py` (crop, persistence, export), `project.py` (working directory), `batch.py`, `tags.py`, `arrange_auto.py`.

## Data layout

```
<working dir>/
  fpa_project.json      mode (copy | in_place) + external sources
  <set>_aligned/        exports ({idx:04d}.jpg|png|mp4|mov)
  <set>_aligned/fpa_export.json   which original each numbered export came from
  .fpa/sets/<set>/      focal_points.json, .fpa_cache/, media/
<each set's media folder>/montage.json   tags (Montage's sidecar)
```

`focal_points.json`, `montage.json` and `fpa_export.json` are read by Montage (TouchDesigner); see `AGENTS.md` for the field contract. Tags live in the media folder because that is where Montage's library scan looks; sidecars written into `.fpa/sets/<set>/` by v0.5–0.6 are merged into it once (the old file is kept as `montage.json.merged`).

**Open in Montage**: `GET /montage` reports whether Montage is installed (`montage_link.montage_root`: `FPA_MONTAGE_ROOT` > pref `montage_home` > older pref `montage_root` > `~/Dev/montage`; must hold `bridge/webui.py`). Tag suggestions read Montage's library index from `INDEX` in Montage's `bridge/paths.py` (loaded by path), else `~/Library/Caches/Montage/library/index.json`. `POST /montage/open {arrangement?}` finds Montage's web UI on ports 9890–9899 (`/api/info`), starts it detached from Montage's `.venv` when none answers, and opens `http://127.0.0.1:<port>/#/make/cut?folder=…&use=aligned|source&name=…&arrangement=…`. `use=aligned` only when `fpa_export.json`'s `order` equals the current order. Montage links a folder to a working directory only through the folder or its parent, so a set added from elsewhere is handed over as its `<set>_aligned` folder once exported (Montage maps the exports back to the originals for `use=source`).

**Work in place** (`mode: in_place`): export calls `export_in_place()` instead of `export_aligned()`. It renders every item into `<source>/.fpa_in_place/`, then moves replaced originals and discarded files to the Trash (`send2trash`; a file that cannot be trashed is kept, renamed), moves the rest in as `{i:04d}_{original name}{ext}`, rewrites `focal_points.json` (`order`, `original_names`, `_meta.in_place_exported`; focal data of replaced items reset) and renames the `montage.json` keys. `POST /workdir/mode {mode}` switches; `POST /export {mode}` overrides it for one export.

## Environment variables

| Variable | Purpose |
|----------|---------|
| `FPA_ROOT` | Path to the checkout (desktop app outside the repo) |
| `FPA_PYTHON` | Python executable for the API |
| `FPA_PREFS` | Prefs JSON instead of `config.json` |
| `FPA_API_PORT` / `FPA_WEB_PORT` | Run a second dev copy beside `npm run dev` |
| `FPA_MONTAGE_INDEX` | Montage library index for tag suggestions, instead of the one Montage names (empty disables) |
| `FPA_MONTAGE_ROOT` | Montage's folder, instead of the `montage_home` pref / `~/Dev/montage` (Windows: that or `C:\Dev\montage`) (empty disables) |
| `FPA_PARENT_PID` | Set by the desktop shell: the API exits when that process ends |

## Desktop engine

The desktop app starts the API (`python -m api.app`) and passes its own process id in `FPA_PARENT_PID`; the API exits as soon as the app is gone, even after a crash or force quit, and the app also stops it on quit. At start, if port 8765 is held by an engine from this same checkout (`GET /health` reports `pid` and `root`), that leftover engine is stopped first. Anything else on the port is left alone, such as the engine of another copy of the app: this copy's engine then gets a free port. The page learns port and owner from `window.fpaEngine` and refuses an engine that another app started (`parent` in `/health`).

The API answers the app's own pages and programs that are not browsers (`curl`, scripts). Requests from any other web page get 403, also for pictures, scripts and frames, which carry no `Origin` (`OwnPagesOnly` in `api/app.py`).

## Command line

`./focalpoint --help` — the CLI works on plain folders (`fix-extensions <folder> [--tree] [--dry-run]`, export, …).

## Tests

```bash
./venv/bin/python -m pytest tests/ -v
```

## Help pages and screenshots

The Guide pages live in `docs/user/` and are copied to `web/public/docs/user` by the build scripts. Screenshots (`docs/user/img/*.webp`) are made from generated demo pictures:

```bash
./venv/bin/python scripts/make_help_demo.py /tmp/fpa-demo
FPA_PREFS=/tmp/fpa-demo/prefs.json FPA_API_PORT=8775 ./venv/bin/python -m api.app
FPA_API_PORT=8775 FPA_WEB_PORT=5183 npm --prefix web run dev
node scripts/capture_help_screens.mjs http://localhost:5183 docs/user/img /tmp/fpa-demo
```

Run the two servers in their own terminals. The capture script drives headless Chrome and draws the numbered markers; each page explains the numbers under its picture, so keep both in step.

## Diagnostics

**Check setup** (Troubleshooting) calls `GET /diagnostics`: Python and package versions, ffmpeg / ffprobe and the `libx264` / `hap` encoders, the depth model cache, the working directory and the Montage index.

See [Install & build](getting-started.md) for setup, desktop builds and releases.
