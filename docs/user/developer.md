# For developers

Technical notes for running, building and extending the app. Day-to-day use is covered in the **Guide** tab.

## Stack

React (Vite) front end, FastAPI back end (`api/app.py`, port **8765**), optional Tauri desktop shell that embeds the UI and starts the API from the project venv. Core logic is UI-free Python: `aligner_core.py` (crop, persistence, export), `project.py` (working directory), `batch.py`, `tags.py`, `arrange_auto.py`.

## Data layout

```
<working dir>/
  fpa_project.json      external sources
  <set>_aligned/        exports ({idx:04d}.jpg|png|mp4|mov)
  .fpa/sets/<set>/      focal_points.json, montage.json, .fpa_cache/, media/
```

`focal_points.json` is read by Montage (TouchDesigner); see `AGENTS.md` for the field contract.

## Environment variables

| Variable | Purpose |
|----------|---------|
| `FPA_ROOT` | Path to the checkout (desktop app outside the repo) |
| `FPA_PYTHON` | Python executable for the API |
| `FPA_PREFS` | Prefs JSON instead of `config.json` |
| `FPA_API_PORT` / `FPA_WEB_PORT` | Run a second dev copy beside `npm run dev` |
| `FPA_MONTAGE_INDEX` | Montage library index for tag suggestions (empty disables) |

## Command line

`./focalpoint --help` — the CLI works on plain folders (`fix-extensions <folder> [--tree] [--dry-run]`, export, …).

## Tests

```bash
./venv/bin/python -m pytest tests/ -v
```

## Diagnostics

**Check setup** (Troubleshooting) calls `GET /diagnostics`: Python and package versions, ffmpeg / ffprobe and the `libx264` / `hap` encoders, the depth model cache, the working directory and the Montage index.

See [Install & build](getting-started.md) for setup, desktop builds and releases.
