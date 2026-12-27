# AGENTS.md

Guidance for AI agents (or humans) working on this project. Read this before making changes.

## What this project is

**Focal Point Aligner** — click a focal point on each photo (or video work-frame) in a set; export aligned media at a shared target size. **Fill** (default) centers that point and covers the canvas (JPEG / MP4); **Place** anchors the picture at that point anywhere on a transparent canvas (PNG / HAP Alpha `.mov`).

Current GUI: **React (Vite) + FastAPI**, with an optional **Tauri** desktop shell (macOS `.app` / Windows NSIS). There is no PyQt GUI.

Workflow:

1. Opener = **working directory** + set list (see "Working directory"). Choose / Recent working dir → **Add folders** (multi-select, "Subfolders as sets", Tauri drag-drop) / **Add from URLs** (downloads into the workdir) / **Add from phone…** (new captures by cable, and set zips from the phone app; see "Add from phone") / **Tools** (Merge sets…, Fix extensions…) → open a set or **Work through** pending sets. Target size lives in the Aligner header (`_meta.target_width/height` restores it per set). Header menu: Recent, **Help** (in-app guide, `docs/user/`; native Help menu in the Tauri shell), **theme** (light / dark / system via `web/src/theme.js`, `data-theme` + `fpa-theme` in localStorage). Opener messages go to the bottom status line (never inserted into the page flow).
2. **Original**: previous / next side panes per the **Neighbours** setting (see "Neighbours layout"); click/drag focal; wheel resizes crop box; Enter / double-click saves and advances; **X** / **Shift+middle-click** discards. Stage background is a **theme-aware checkerboard** (light tiles in light mode, dark in dark). Header can change target size mid-session (live crop/preview retarget). Action-bar **Duplicate** is right-aligned. For **videos**, a scrubber under the stage sets work/in/out frames; **Shift+click** the track (between In/Out) adds a **keyframe** at the current focal+crop_scale; click a diamond marker for ease (linear / ease-in / ease-out / ease-in-out) or Delete; drag markers to retime. Focal moves write the keyframe at the playhead. **Del** clears all keyframes (and the focal) for that clip (destructive hotkey styling).
3. **Preview**: aligned crop of the **same** `current_idx`. Drag to pan focal; middle-drag / wheel / Zoom ± to change `crop_scale`; **Flip X** (upside down) / **Flip Y** (left ↔ right) icon toggles (draft dirty includes flips; pan deltas negate under flips); optional aligned neighbours beside / above-below the frame (Neighbours setting); neighbor Overlay (±0.1 opacity, clamped when no neighbor) is **screen-centered** in the toolbar (grid `1fr auto 1fr`); Compare (C) + Commit (**Enter** when draft is dirty and not comparing). For videos: **Play** / **Space** loops the trim with interpolated keyframes (pausing lets a selected keyframe go, or returns to it when it has unsaved changes: `crop.js` `pauseAt`); a right-aligned **Keyframes** action-bar popover (same row as Size / Guides / Details) shows `selected/total` and selects by ordinal (1…N); progress shows `i/N` of the trimmed span. Toolbar is one row of compact icon buttons (tooltips on hover): left Compare/Commit/flips/Zoom · center Overlay · right Play/Wrap.
4. **Arrange**: one toolbar row — Original/Aligned + Reverse + slots 0–6 + Play / Open in Montage + Zoom (see "Montage link"). AutoArrange Color/Depth/Lead/Faces icons live on the action bar with an Info popover; progress floats above that cluster. Drag thumbnails to reorder; video thumbs show a small ▶ badge; Reverse toggles order in the active slot (button stays lit while reversed); hotkeys `0`–`6` recall slots; Manual DnD commits to a slot when leaving Arrange.
5. **E** / Export writes `{idx:04d}.jpg` / `.mp4` (Fill) or `.png` / `.mov` HAP Alpha (Place) into `<workdir>/<set>_aligned` (ffmpeg required for video; live SSE progress; focals JSON is kept). With **Work in place** (Opener switch, per working directory; the export dialog can switch for one export) it replaces the files in the set's own folder instead: see "Work in place".
6. **Esc** (or Done) returns to the set list; while working through it opens the next pending set.
7. Original **D** duplicates the current media (`name__dup.ext`: a copy beside plain-session media, a symlink in `state/media/` for workdir sets) and inserts it after the current index with the same focal/crop/framing settings (videos deepcopy keyframes).
9. **Framing** (Fill / Place) per item with a set default: see "Framing: Fill / Place".
8. **Tags** (Montage `montage.json`): Original has a tag row under the stage (**T** focuses its input); Arrange has a **Tags** popover on the action bar for the multi-selection. See "Tags (montage.json)".

## One command for the GUI

```bash
npm run dev
```

(`npm run dev` → `scripts/run-dev.mjs` → `dev.sh` on Unix / `dev.ps1` on native Windows.) Creates `./venv` if needed, installs Python + `web/` deps, starts FastAPI on **8765**, Vite on **5173**, opens the browser. Requires Node.js and Python 3. Windows desktop/dev should use PowerShell, not WSL.

Dev env overrides: `FPA_PREFS` (prefs JSON path instead of `config.json`), `FPA_API_PORT` (Vite proxy target, default 8765), `FPA_WEB_PORT` (Vite port, default 5173). Use these to run a second copy beside a running `npm run dev` without touching its prefs.

Opener pickers use `POST /dialog/folder` (`multiple: true` → osascript "with multiple selections allowed" / Windows Explorer picker / zenity `--multiple`; returns `{path, paths, cancelled}`) or the Tauri dialog (a cancel there returns nothing; it does not fall through to the engine's picker). Import can also pick a `.txt` via `POST /dialog/file`. Windows pickers live in `api/win_dialogs.py` (v0.6.3): PowerShell, STA, no console window, `IFileOpenDialog` with `FOS_PICKFOLDERS` (+ `FOS_ALLOWMULTISELECT`) compiled with `Add-Type` (FolderBrowserDialog fallback), `OpenFileDialog` for files, a hidden top-most owner form so the picker opens in front, output forced to UTF-8 (PowerShell's default code page mangles `Café` / drops `Łódź`).

## Desktop (unsigned Tauri)

- Bundle targets: macOS `app` + Windows `nsis` in `src-tauri/tauri.conf.json`
- macOS: `./build_macos.sh` / `npm run build` → `src-tauri/target/release/bundle/macos/Focal Point Aligner.app`
- Windows: `.\scripts\build_windows.ps1` → `src-tauri\target\release\bundle\nsis\`
- Windows **portable zip** (exe + Python sources + venv for a collaborator): `.\scripts\pack_windows_portable.ps1` → `releases/FocalPointAligner-portable-v*.zip` (build on native Windows; no signing cert required)
- `./scripts/open-app.sh` / `.\scripts\open-app.ps1` set `FPA_ROOT` and open the built app
- First open: if macOS blocks it, System Settings → **Privacy & Security** → **Open Anyway** (Gatekeeper); Windows may show SmartScreen (unsigned)
- Dev/checkout shell embeds the web UI and spawns project venv Python `-m api.app` (needs this checkout + venv, or `FPA_ROOT` / `FPA_PYTHON`); portable zip embeds its own `venv` next to the exe
- Engine lifecycle (`src-tauri/src/lib.rs`): the shell passes `FPA_PARENT_PID`, and `api.app.exit_with_parent()` exits the engine when the app process ends (even a crash / force quit). On quit the shell first has the page save (`ask_page_to_save` evals `window.fpaBeforeClosing()` in `web/src/api.js`: the edit registered with `onClosing(save)`, then every request that changes something), waits for its knock on a loopback port at most `LAST_SAVE_WAIT` (1.5 s; no Tauri event, because Cmd+Q / Dock Quit go straight to `RunEvent::Exit` with the main thread blocked), then kills the engine (managed state is not dropped). The close button, Alt+F4 and File > Exit on Windows (an item of ours: the stock one ends the event loop at once) go through `save_and_exit`. `cargo test` in `src-tauri` covers the wait. At start, if port 8765 answers `/health` with `pid` + `root` of this same checkout, the leftover engine is stopped first; anything else on the port is left alone (logged).
- User docs: `docs/user/` bundled as Tauri resources; native **Help** menu emits `open-docs`; `web/src/Help.jsx` viewer (+ Help button in browser). See "Help, help levels, tour"
- Dev shell: `npm run desktop`

## Working directory (`project.py`)

The GUI works on a **working directory**; originals are never written (the only file added to a source folder is `montage.json`, when tags are edited).

```
<workdir>/
  fpa_project.json      external sources {"version": 1, "sources": [{name, path, added}]}
  <set>_aligned/        exports (same "done" rule as batch); `.fpa_export/` in it while one runs
  <set>_aligned/fpa_export.json   export record (see "Montage link")
  .fpa/sets/<set>/      focal_points.json, .fpa_cache/, media/ (duplicate links, split parts)
  <folder>/             in-workdir sets (URL imports land here)
```

- Sets = media subfolders inside the workdir (`media_subfolders`, skips dot-folders, `*_aligned`, `discarded`, `_preview_`) + external folders from `fpa_project.json`. Names come from the folder; clashes get `-2`, `-3`. `add_sources(paths, expand)` adds each media subfolder when a folder has no loose media (or always with `expand`); paths inside the workdir are skipped. First add **copies** an existing `focal_points.json` / `montage.json` into the set's state dir (`_seed_state`).
- Working copy follows its source (v0.6.2, `_seed_state` / `_refresh_from_source`): beside the copied `focal_points.json`, `.fpa/sets/<set>/.focal_points.source.json` (`SEED_BASE`) holds the source's file as last copied. When the source's file differs (DepthSeg re-ran), it is merged into the working copy with `focal_merge.merge_focal_data(top="merge")`. If the set edited an entry the source also changed, listing only flags it (`.focal_points.source-changed.json`, `set_info.source_changed {source, at, conflicts}`, Opener chip **Source changed**); opening the set (`core_config` → `resolve=True`) merges with the set's edits winning and puts a sentence in `Project.refresh_notes[name]`, which `/workdir/open-set` shows as the session's `external_merge` note. Copies made before 0.6.2 (no `SEED_BASE`): a source not newer than the copy just records the base; a newer one is merged with every differing entry treated as an edit. Online-only sources are not read.
- `Project.core_config(name, …)` → core config with `input_folder` = source (read-only), `state_folder` = `.fpa/sets/<set>`, `output_folder` = `<workdir>/<set>_aligned`.
- `import_archive(zip_path, report=None)` (**Add from phone**): the phone app's "Send to Mac" zip (`<Set name>.zip` → one top folder `<Set name>/` with the photos, `focal_points.json`, optional `montage.json`; files at the zip root use the zip's stem) becomes a new in-workdir set. Name via `_archive_set_name` (safe folder name, never `*_aligned` / hidden / `discarded`), unique (`-2`, `-3`, case-insensitive) against set names, everything in the workdir, `<name>_aligned*` and `.fpa/sets/*`. Absolute paths, `..` and symlink members refuse the whole zip; `__MACOSX/`, `.DS_Store`, `._*` are ignored; deeper folders and files that are not media (`MEDIA_EXTENSIONS`) / `focal_points.json` / `montage.json` are skipped and reported. Extracts into a hidden `.fpa-import-<id>/` in the workdir, then renames into place (a failure removes it). `focal_points.json` is written to `.fpa/sets/<name>/` (with `_meta.source_folder`), not beside the media; `montage.json` stays beside the media (dropped when `tags.read_sidecar` refuses it). Refused when the unpacked size does not fit on the disk. `report` gets `media`, `skipped`, `focal_points`, `tags`; `step(bytes)` runs after each piece written and may raise to stop.
- `merge(names, dest_name, use_aligned)` copies into a new in-workdir set via `merge_folders(..., prefixes=names)`; never deletes. `fix_extensions` renames only in-workdir sets and moves keys in the state JSON + sidecar.
- API: `POST /workdir/open {path}` (prefs `workdir`, `recent_workdirs`, max 8), `GET /workdir`, `/workdir/add {paths, expand}`, `/workdir/remove {name}`, `/workdir/open-set {name}`, `/workdir/next {reset}` (work through pending; `App.finish` calls it), `/workdir/merge {names, dest_name, use_aligned}`, `/workdir/fix-extensions {dry_run}`, `/workdir/import-archive {path}` (the `/workdir/add` payload plus `added: [name]`, `name`, `media`, `skipped`, `focal_points`, `tags`; 400 with the message for a bad zip / no media). Vite proxies `/workdir`.
- **Choose a .zip…** in the Opener's Add from phone dialog picks a `.zip` with `pickFile(title, ['zip'], 'Zip archive')` (`POST /dialog/file {title, types, label}`; `label` names the Windows filter; Tauri dialog plugin filter); a `.zip` dropped on the window (Tauri drag-drop) is imported the same way, folders in the same drop are added as before. Outcome on the status line.
- Old `/session`, `/batch*`, `/import` and the CLI keep working on plain folders (`state_folder` defaults to `input_folder`).

## Add from phone (`phone_import.py`, `web/src/PhoneAdd.jsx`)

- **Phone folder** (pref `phone_folder`, per computer; where Image Capture imports to) and **Downloads** (`~/Downloads`, env `FPA_DOWNLOADS` for tests / a second copy) are only read. `scan(...)` → `{days: [{day, photos, clips, voice, live, heic, bytes}], zips: [{path, name, media, bytes, day}], already, online_only, unreadable {ext: n}, problems, heic_available}`. The phone folder is searched 8 levels deep, without dot-folders, symlinks, `*_aligned`, `.photoslibrary`, the workdir, other workdirs (`fpa_project.json`) and the voice folder; `check_phone_folder` refuses one inside the workdir or a Photos library. In Downloads only zips whose `focal_points.json` has `_meta.made_on == "phone"` are listed; loose files there are ignored.
- Date taken: EXIF `DateTimeOriginal`; MP4 / MOV / M4A `com.apple.quicktime.creationdate` (wall time where it was filmed), else `moov/mvhd` (UTC → local; parsed here, no ffprobe); else the file's mtime (`_local_time`: before 1970 too; such copies are dated 1970). The same contents twice in the phone folder are one item. A day starts at 04:00. Live Photo movie = `.mov` ≤ 5 s beside a photo with the same stem taken within a minute (whole time-zone offsets allowed): left out, recorded with its photo.
- `add(project, days, zips, …)`: a day's pictures go through `Project.create_set(base, write)` (hidden temp folder → rename; state JSON with `_meta` + `order` = order taken) into `<workdir>/<YYYY-MM-DD>[-2]`; `heic_to_jpeg` (pillow-heif; libheif applies the rotation, ICC → sRGB, EXIF kept, q95 4:4:4); the kind is decided by the file's first bytes, not its extension. Voice → pref `voice_folder`, default `<workdir>/Voice for Live`, as `<day> <name>`. A failed file is in `failed` and stays new; a file whose size or date changed since the look counts as still being copied; `Cancelled` drops the day or zip in progress.
- Ledger `phone_imports.json` beside the prefs file (`{version, files: {"<bytes>|<crc of start, middle, end; voice: of all>": when}}`; phone zips `zip|<crc of the members' CRCs>`); `/workdir/import-archive` records its zip too. `everything` lists / adds recorded files as well.
- API: `GET /workdir/phone?everything=`, `POST /workdir/phone/folders {phone_folder?, voice_folder?}` ("" resets), `POST /workdir/phone/add {days, zips, everything}` → SSE (`copy` in bytes, `complete` with the report + `/workdir` payload, or `error`; 409 while one runs), `POST /workdir/phone/cancel`.
- UI: dialog ticks everything of the newest day (`defaultPicks`), looks again when the window gets the focus, wording in `phoneAdd.js`.
- Tests: `tests/test_phone_folder.py` (all media made up; needs `pillow_heif`).

## Work in place (archive mode)

The one exception to "originals are never written": a working directory with `mode: "in_place"` (`fpa_project.json`; `Project.set_mode`, `POST /workdir/mode {mode}`, default `copy`). Meant for tidying folders the user keeps.

- Core config `export_mode` (`copy` | `in_place`, from `Project.core_config`); snapshot exposes `export_mode`, `in_place_exported`, per image `original_name`. In place the core does not create `<set>_aligned`.
- `POST /export {mode?}`: `mode` overrides the session's `export_mode` for that export. In place → `export_in_place(orientation)`; the final SSE event carries `mode`, `exported`, `kept`, `trashed`, `errors`, `folder` and the reloaded `session` (the UI applies it: files were renamed).
- `export_in_place`: names from `in_place_names()` = `{i:0{w}d}_{original stem}{ext}` (w ≥ 4; ext from the export format, or the file's own when it has no focal). Steps: render every item with a focal into `<source>/.fpa_in_place/` → write what is needed to finish into `.run.json` there (`in_place.py`) → only then move each replaced original and every discarded file to the Trash (`move_to_trash` = `send2trash`; symlinked duplicates / files in the state `media/` are ours and just unlinked; a file that cannot be trashed is kept, renamed, and reported) → move kept items into staging under their new names (symlinked duplicates are copied) → move everything into the folder → rewrite `focal_points.json` (`order`, `arrangements = {original: order}`, `original_names {new: original}`, `_meta.in_place_exported`; entries of replaced items dropped, since their pixels changed; kept items keep theirs) → tags (`montage_tags.park_keys` before that file is written, `unpark_keys` after) → clear the cache → delete the record and the folder → re-init the core from its config.
- A stopped run (`_settle_in_place`, on core init and before an in-place export): with only `.rendering` in the folder nothing had changed, so the renders are deleted; with `.run.json` the second half (`_finish_in_place`) runs again from the record and skips what is done. Files are known by size + mtime (whole seconds after Dropbox). The text goes into `external_merge`. Nothing is touched, and `InPlaceStopped` says why, when a file is missing or changed, the record is another computer's (`computer()`: the machine's id), or `in_place.folder_lock` is held (still running). Every such message must name a way out: for the first two, an empty folder `finish work in place` (`in_place.FINISH`) in the media folder means "go on" (taking over another computer's run uses it up, missing files are asked again). Once originals move, `.rendering` says `moving`: without a record nothing in the folder is deleted then. A leftover without either file is from 0.8.1 or older: moved back by hand. Merge and Fix extensions skip such a folder (`in_place.unfinished`).
- `original_name(idx)` uses `original_names`, else strips a `^\d{4,}_` prefix when the folder was exported in place before, so re-exports renumber instead of stacking.
- Set status: in place a set is **exported** (UI "Archived") when `_meta.in_place_exported` is set; in copy mode either rule counts, and an export that was stopped or lacks a file does not (see "Export record"). `output` in the set list is the source folder.
- UI: `ExportModeSwitch` (`web/src/ExportMode.jsx`, constants and `inPlaceNames` in `exportMode.js`) on the Opener (`.mode-row`, red when in place, fixed-height note) and in the export dialog (red `.in-place-warning` listing what is replaced / renamed / trashed and the first new names; buttons read "Replace · Landscape"). Aligner header shows an **In place** badge. In place the Opener hides Merge's "Use aligned exports", lets Fix extensions rename every set, and says "Exports replace the files in each set's folder".
- Tests: `tests/test_in_place.py` (fake Trash via monkeypatching `aligner_core.move_to_trash`; never the real Trash).

### Core: media folder vs state folder

- `FocalPointAlignerCore` config `state_folder` (default = `input_folder`). `json_path` and `cache_root` live there; `sidecar_folder` (montage.json) is the media folder (see "Tags"). `virtual_media = state_folder != input_folder`.
- Virtual media: **discard** only adds the name to `discarded` (no move); **duplicate** makes a symlink (copy fallback) `name__dup.ext` in `state/media/`; split parts go there too; invalid files are discarded by name. `_meta.source_folder` is written so readers find the media.
- Discard stashes the file's saved entry in `discarded_entries` (persisted under its filename while it is in `discarded`, not in `order`); `restore_discarded(name)` (`POST /discard/restore {name}`) appends it at the end and re-applies that entry. Arrange shows a **Discarded (n)** popover. Snapshot exposes `discarded` (restorable names), `state_folder`, `virtual_media`.
- Entry build / apply are `_entry_for(idx)` / `_apply_saved_entry(idx, coords, path)`; use them instead of duplicating save/load field lists.

## Framing: Fill / Place

Vocabulary follows editors (FCP Spatial Conform Fit/Fill + Transform, Figma Fill/Fit/Crop, CSS `object-fit`). **Fill** is the original behavior and its output is unchanged.

- Per item: `framing` (`fill` | `place`; default `_meta.default_framing`, else `fill`), `place_x` / `place_y` (canvas position of the focal, 0–1, clamped to `PLACE_RANGE` −1…2, default 0.5), `trim` (`[x, y, w, h]` oriented **unflipped** source px, or absent). `crop_scale` keeps its meaning; Place clamps to `MAX_PLACE_SCALE = 64` (`clamp_place_scale`).
- Math (`aligner_core.py`, ported in `crop.js`, parity test via node): `s = max(1, cover) / crop_scale`; source rect mapped to the canvas `w, h = target / s`, `x = fx − place_x·w`, `y = fy − place_y·h` (`compute_place_rect`; at place 0.5 it equals `compute_crop_frame`, so Fill → Place keeps the look). `render_placed` → BGRA, alpha 0 outside the (trimmed) picture; INTER_AREA when shrinking, LANCZOS4 when enlarging. `render_framed` dispatches. Presets `place_preset_crop_scale('fit'|'fill'|'1:1', …, trim)`. Flips apply first (`flip_trim`, focal mirrored); place is in **output** space (drag deltas are not negated under flips; the browser draws unflipped under a mirrored context with `1 − place` on flipped axes).
- Videos: keyframes may carry `place_x` / `place_y` (lerped with the key's ease; keys without them use the clip value). `framing` / `trim` are clip-wide. `interpolate_place_from_keyframes`, `place_at(idx, frame)`; JS `interpolateFromKeyframes(kfs, frame, placeDefault)` returns `placeX` / `placeY`.
- API: `POST /focal` accepts `framing`, `place_x`, `place_y`, `trim`, `clear_trim`; `POST /framing {index, framing?, place_x?, place_y?, trim?, clear_trim?}` changes framing / trim **without** touching the focal or keyframes (switching to Fill re-clamps `crop_scale`); `POST /session/defaults {default_framing}`; `/video/keyframe` accepts `place_x` / `place_y`. Framing set before a focal is still saved (entry without `focal_x`).
- UI: action-bar **Framing** popover (this item / set default; **F** toggles) on Original + Preview. Preview in Place: checkerboard canvas, drag moves `place_x/y` with snapping (picture edges / center / focal → canvas edges, center, thirds; 6px; Alt off; amber guides), wheel / middle-drag scale around the focal (no bake), toolbar Fit / Fill size / 1:1 / Center. Original in Place: frame = `computePlaceRect`, checkerboard where the picture does not reach, **Trim** tool (**K**, action-bar button; drag a box, double-click clears; dashed amber box).
- Previews: Place previews are PNG (`preview_path` tag `…p`); `alignedPreviewUrl` adds framing / place / trim to the query so caches never show a stale frame.

## Neighbours layout

- Action-bar **Neighbours** popover (`NeighborsPanel`, icon-only value) on Original and Preview, **N** cycles beside → stacked (above & below) → off for the current tab. Per tab in localStorage `fpa-neighbors` (`{original, preview}`, defaults `beside` / `off`).
- Original: `.workspace.neighbors-<layout>` grid; tracks `minmax(0, Xfr) 6px … ` as columns (beside) or rows (stacked). Sizes per direction in `fpa-original-panes` (`{beside: [prev, stage, next], stacked: […]}`, shares of 100; old `fpa-original-cols` migrates to `beside`). `dragSplit` clamps a pane to 0–`PANE_MAX` (45) with the stage ≥ `PANE_MIN_STAGE` (30); under 3 it closes (`.side-closed` placeholder keeps the grid). Stacked side panes put the label sideways and hide the name.
- `SplitHandle({axis: 'x'|'y', onBegin, onDrag, onReset})`: pointer events with pointer capture (mouse, pen, touch; `touch-action: none`, 6px wider grab zone), double-click resets.
- Preview (`PreviewStage` props `neighborLayout`, `neighborShare`, `setNeighborShare`, `onGo`): the frame fits into `share` of the viewport along the neighbours' axis (`fpa-preview-neighbor-share`, 0.2–1, defaults 0.62 / 0.6); `NeighborCell`s are absolutely positioned against `.preview-frame-wrap` at the frame's size (aligned preview via `sequenceUrl`, centred crop without a focal), clipped by the viewport, click = go there. Two `.preview-share-handle`s on the frame edges change the share (the frame stays centred, so it grows twice the drag). The onion-skin overlay is unchanged.

## Size presets & live retarget

- Opener and Aligner expose ratio chips (16:9, 2:1, 1:1, 4:5, 4:3) and typical resolutions (720p–4K, social squares, etc.). Width/Height remain editable.
- `POST /session/target` updates `target_width`/`target_height`, prefs, clears preview cache, and marks all previews dirty. Crop overlays and Preview recompute immediately.

## Video media

- Extensions: `.mp4`, `.mov`, `.m4v`, `.webm`, `.hap` (with images under `MEDIA_EXTENSIONS`). Invalid videos go to `discarded/invalid/` like bad images.
- Discovery / batch folders treat videos as media (same queue / merge rules).
- Session images include `media_kind` (`image`|`video`) and for videos: `fps`, `frame_count`, `duration_ms`, `in_frame`, `out_frame`, `work_frame` (defaults `0`, `frame_count-1`, mid), and `keyframes` (list of `{frame, focal_x, focal_y, crop_scale, ease}`).
- Original stage uses `GET /media/frame/{idx}?frame=N` (cached under `.fpa_cache/frames/`). Thumbs / Preview load the **work_frame**. **AutoArrange samples `in_frame`** (trim start).
- Scrubber: In/Out handles + work playhead; Shift+click adds keyframe; marker click → ease popover / Delete; drag to retime (no neighbor crossing). Range: `POST /video/range`. Keyframes: `POST /video/keyframe`, `/move`, `/ease`, `/delete`.
- Keyframes store focal + `crop_scale` (flips stay clip-wide). `ease` on keyframe *i* governs i→i+1. First focal on a video seeds In/Out (+ work) keyframes. Export interpolates per frame; Preview play uses the same curves client-side (`crop.js`).
- **Frame n = the n-th decoded frame** (presentation order), also on VFR phone clips. Do not seek with OpenCV `CAP_PROP_POS_FRAMES` (it converts n to a time with the average fps and lands frames off on VFR). `video_frame_times()` reads the packet pts table with ffprobe (no decode, cached per file/mtime); `extract_video_frame` / `iter_video_frames` seek ffmpeg to the midpoint between frames n−1 and n and read PPM via `image2pipe` with `-fps_mode passthrough`. Without ffmpeg they decode sequentially from frame 0 with OpenCV. `fps` stays the **average** rate (`avg_frame_rate`); Montage reads it, along with `frame_count` / `in_frame` / `out_frame` / `work_frame` / `keyframes`, so keep those fields stable.
- Frame / thumb cache names carry a `d` tag (`_d{n}.jpg`, `_vd{n}.jpg`) so stale seek-based JPEGs are not reused.
- Frame decode: ffmpeg path above (also covers HAP / codecs OpenCV cannot open; `probe` via ffprobe). Aligned export still pipes BGR24 → ffmpeg `libx264`.
- Aligned export: images → `{idx:04d}.jpg`; videos → `{idx:04d}.mp4` (decode in..out inclusive, apply flips + interpolated focal/scale + `render_aligned`, pipe BGR24 to ffmpeg `libx264` / `yuv420p`). **Place** items → `{idx:04d}.png` (RGBA) / `{idx:04d}.mov` (raw `bgra` pipe → `-c:v hap -format hap_alpha`, codec tag `Hap5`, size padded with transparent pixels to a multiple of 4). Rendered into `<export folder>/.fpa_export/` first, see "Export record". Requires system **ffmpeg** on `PATH` (no new pip dep). Missing ffmpeg → per-item SSE `item_error`. The export dialog shows the destination and a count per format.
- Persist `in_frame` / `out_frame` / `work_frame` / `keyframes` on video entries in `focal_points.json`.

## Stills from a clip (TI-34)

Frames of a clip become pictures in the set. Desktop: Original action bar, clips only (`IconStillsReplace` **Replace with stills**, `StillsPanel.jsx` popover **Stills from this clip**; no hotkey). Phone: clip bar **⋯** menu (`ClipBar` `onReplaceStills` / `onStills(head)`), `phone/StillsSheet.jsx` full-screen sheet.

- Rules (pure, Python in `aligner_core`, port in `web/src/engine/stills.js`, parity in `tests/test_phone_engine.py`): `normalize_section` (`{from, to, every | count, place, position?}`, clamped, from > to swapped, default every 12, place default `after`), `section_frames` (step from..to, or N spread with `floor(x + 0.5)` = JS `Math.round`, deduped), `still_holds` (gap to the section's next still, `round(gap / fps · 60)` clamped 1–600; last = step, or previous gap with a count, or the section's length alone), `place_stills(order, clip, groups, keep_clip)` (gaps counted in the order before the stills; `in_place` before the clip, `after`, `start`, `middle` = n // 2, `end`, `position` p → gap p − 1, `spread` = round(j · len(base) / (m − 1)) over the items that stay; same gap keeps section order; without keep the clip leaves), `tags.thread_name` / `threadName` (stem lower case, spaces `_`, no `( ) & | !`, else `clip`). The last step / count is localStorage `fpa-stills-last` (`readLastChoice`, `wholeTrim`).
- Core `extract_stills(idx, sections, keep_clip, progress, clip_timing=False)` → `{stills, token, clip, kept, positions}`, raises `StillsError` (picture, refused write, > `STILLS_MAX` 300, unreadable frame, `Cancelled` when `progress` returns False): one `iter_video_frames` pass from the lowest to the highest frame wanted (frame n = n-th decoded), JPEG q95 full size into `<extra_media_folder>/.fpa-stills-<pid>-<ms>/`, moved in only when all are written (a failure removes moved files and the temp folder). Names `_still_paths`: `<clip stem>__f00123.jpg`, a frame taken twice `…_2.jpg`. Entries: focal / crop_scale from `interpolate_focal_at` (only when the clip has a focal or keyframes), Place position from `place_at` when the clip is Place, the clip's `FRAMING_KEYS`, flips, `hold_frames` only with `clip_timing` (default off: no hold, the player's pace decides; Stills sheet / panel switch **Keep the clip's timing**), `from_clip` / `from_frame` (kept in the per-item `framing` dict like the hold, written by `_entry_for` for stills via `still_origin`, read back by `_apply_saved_entry`; both in `OWN_ENTRY_KEYS`). `_insert_files(idx + 1, …)`, `_insert_in_slots` (every arrangement slot: right after the clip), `tags.add_stills` (one write into the stills' own sidecar: the clip's entry minus Resolve keys, `thread` = the clip's own thread or `thread_name(stem)`), set aside = `discard_current(save=False)`, then `apply_arrange_order(place_stills(...))`, current = first still, one save. `undo_stills(token)` (last 5 runs, memory only): drops the stills (and their files, thumbs, previews, sidecar entries via `tags.drop_keys`; also ones discarded since), restores a set-aside clip, the order and the slots.
- `_insert_files(at, paths, entries)` / `_copied_entry(idx, with_video)` / `_drop_index(idx)` are the one place that shifts per-index state (`_INDEX_DICTS`, `_INDEX_SETS`); `split_video_at`, `duplicate_current`, `discard_current` use them.
- API: `POST /video/stills {index, sections, keep_clip, clip_timing}` → SSE (`start`, `stills` per still with `done` / `total` / `filename`, `complete` with the report and `session`, or `error`); `POST /video/stills/cancel` (between stills; also set when the client goes away); `POST /video/stills/undo {token}` → snapshot (400 when there is nothing to undo).
- Desktop UI: progress as a `.toast.info.stills-progress` with Cancel, then a toast with Undo (10 s); the panel is a `.facts-panel` (out of flow, sections scroll inside), preview line from `stillsPreview`; HELP_TEXT `Replace with stills`, `Stills from this clip`.
- Phone: `stillPlan` / `stillFields(clip, set, frame, hold, w, h)` (desktop fields + `thread`, `from_clip`, `from_frame`, `hold_frames`); `store.makeStills` reads frames with `readerFor(item, 1 << 14)` `frames(lo, hi)` on the reader's queue, JPEG 0.95, stores each item at once and deletes them again on a failure / Cancel; `stillsStorageProblem` (`navigator.storage.estimate`, 0.6 byte/px + 20 MB); `withStills` (slots get the stills after the clip, the clip leaves unless kept; a placement that differs from the active arrangement goes through `withOrder`, so Original is never overwritten); `useSet.insertStills` → `{undo, commit}` (commit deletes a set-aside clip, like Remove). `focalJson.entryFor` writes `from_clip` / `from_frame`; `buildMontageSidecar` writes `thread`.
- Montage reads `thread` from montage.json and shows the tag `thread:<value>` (`bridge/library.py` `scan` → `derived_tags`); checked by `tests/test_video_stills.py` when Montage is installed. Montage does not scan `.fpa/sets/<set>/media/` for unexported stills on every version.
- td-interop: `from_clip` / `from_frame` are new optional `fpa.focal` entry keys (needs a minor contract version on td-interop's side).

## Import download

- `import_download.py` — vendored imgtools download helpers (httpx). Saved extension comes from the **contents** (`sniff_image_format` / `image_extension_for`: magic bytes, PIL fallback; `.jpg`≈`.jpeg`, `.tif`≈`.tiff`), not the URL or Content-Type.
- Fix existing folders: `batch.fix_media_extensions(folder, dry_run)` / `fix_media_extensions_tree(root, dry_run)` (root + subfolders, skips `*_aligned`, dot-folders, `discarded`). Renames files and moves their `focal_points.json` keys, `order`, `discarded` and `arrangements` entries (atomic write); name clashes get `_2`, `_3`. Exposed as `POST /media/fix-extensions {folder, tree?, dry_run?}` (closes the open session if its folder changed), CLI `focalpoint fix-extensions <folder> [--tree] [--dry-run]`, and the Opener button. List naming uses a `{name}` pattern (default `image_urls--{name}` → e.g. `image_urls--cats.txt` → `cats/`). Folder name template (default `{name}`) supports `{name}`, `{n}` / `{nn}` (job index), `{stem}`; persisted as `import_name_pattern` / `import_folder_template` in prefs. `POST /import/download` accepts both.
- `POST /import/download` with `{ dest, name?, name_pattern?, folder_template?, urls? | url_file? | url_folder? }` → SSE progress events, final `{ complete, root, folders }`. The Opener passes the working directory as `dest`, so new folders appear as in-workdir sets; it shows download progress in the import dialog.

## UI style

- Matches the Animator web editor of **TDXFrame** so the creative tools read as one family, plus the shared design system (`~/Dev/design-system`): descriptive icon buttons with matching `title` + `aria-label`, spacing tokens `--space-1…8` (4/8/12/16/24/32/48/64), 32px hit targets with 16px glyphs, popovers absolute (out of flow), layers `--layer-*`.
- Look: flat panels, 2px radius, hairline borders, 12.5px system UI font, mono numerics, uppercase 10.5px section heads. **Amber** (`--amber`) = selected / on / primary action and the current nav dot; **blue** (`--blue`) = focus and Arrange multi-select; red = destructive / errors; green = saved / ok.
- Icons: `web/src/icons.jsx` (20×20 viewBox, stroke 1.6, `currentColor`, named by meaning). Add new glyphs there; do not inline SVG in components.
- Aligner layout: header bar (file meta · tabs · Export/Done) → action bar (`left tools | nav dots + page chips | right tools`) → main stage → bottom hotkey strip. Errors are a fixed `.toast`, not a row in the layout.
- Opener layout: top bar (title · working-dir path · choose · menu with Recent / Help / theme) → sets panel (actions row, `.set-head`, `.set-row`s: name · source with link icon · media · focal · status chip · open / remove) → `.statusbar`. Dialogs (import, merge, fix) are overlays.

## Help, help levels, tour

- Pages: `docs/user/*.md`, plain language for non-technical users. **Guide** tab: `README.md` (Welcome), `screens.md`, `workflow.md`, `framing.md`, `import-batch.md`, `video-keyframes.md`, `keyboard.md`, `troubleshooting.md`. **Developer** tab: `developer.md`, `getting-started.md` (Install & build), About. The Tauri Help menu opens `README.md` / `keyboard.md` / `troubleshooting.md` / `about` by name, so keep those names. After editing, copy to `web/public/docs/user` (`rm -rf web/public/docs/user && cp -R docs/user web/public/docs/user`). Links may point at a heading (`screens.md#work-in-place`, `#heading`): the viewer gives h2–h4 ids `help-<slug>` and scrolls there.
- **Check setup** (`SetupCheck` in `Help.jsx`, shown under the title of `troubleshooting.md`): `GET /diagnostics` → `{version, status, checks: [{id, label, status ok|warn|error, detail, fix}], report}` (engine, OpenCV / NumPy / Pillow, ONNX Runtime, ffmpeg + libx264 + hap encoders, ffprobe, sorting models, working directory, Montage, Montage index, tools' registry). Copy result copies `report`. Also `registry: {found, summary, flags, folder}` (`provenance.registry_status()`: `summary('aligner')` and only the `update` / `incompatible` flags of the vendored `interop_registry.py`; never raises, `"registry not found"` without Dropbox / registry folder; the UI lists the flags under the registry line) and `montage: {home, pref, env, default}` (the Montage line gets **Choose…** (folder picker → `POST /prefs {montage_home}`), **Default**, **Turn off** (`""`); `MontageHomeControl` in `Help.jsx`). Vite proxies `/diagnostics`.
- Help levels (`web/src/helpLevel.js`, localStorage `fpa-help-level`, event `fpa-help-level`; switch in the Help header): **High** explains every control at once, **Medium** = the browser's own `title` tooltips, **Low** = name only after 2.5 s. `HelpTips.jsx` (mounted once in `App.jsx`) lifts `title` off the hovered control into `data-fpa-title` for High / Low and draws `.help-tip`. High's explanation: `data-help` on the element, else `HELP_TEXT` (`web/src/helpText.js`) keyed by `aria-label`, `title`, or the label without a `: …` / `(…)` suffix. New controls only need a good `title` + `aria-label`; add a `HELP_TEXT` line when the title alone does not explain the purpose.
- Tour (`Tour.jsx`, steps in `tourSteps.js`: `OPENER_TOUR`, `ALIGNER_TOUR`): started from Help → Take the tour (or the Opener's empty state) for the current screen. Steps target CSS selectors / `data-tour="…"` (`workdir`, `export-mode`, `add-folders`, `add-urls`, `sets`, `work-through`, `help`, `export`, `done`); a step whose target is not on screen is skipped. While the tour or Help is open, no key reaches the app hotkeys (window capture listener stops propagation).
- Folder naming in Add from URLs is a `<details class="naming">` with a chevron, a live example and a Customize cue.
- Screenshots: `docs/user/img/*.webp` (2× WebP, numbered amber markers explained by the list under each picture). The viewer rewrites relative `img/…` to `/docs/user/img/…` (served from the web bundle, also in Tauri; the Tauri resource glob is `../docs/user/*.md` only) and opens a clicked picture full size (`.help-zoom`, Esc closes it first). Re-shoot after UI changes: `./venv/bin/python scripts/make_help_demo.py <dir>` (generated balloon pictures + a clip, three sets, `prefs.json`), run a copy on it (`FPA_PREFS=<dir>/prefs.json FPA_API_PORT=8775 ./venv/bin/python -m api.app` and `FPA_API_PORT=8775 FPA_WEB_PORT=5183 npm --prefix web run dev`), then `node scripts/capture_help_screens.mjs http://localhost:5183 docs/user/img <dir>` (headless Chrome over the DevTools protocol, no extra packages; markers and crops are defined per shot there) and re-sync `web/public/docs/user`.

## Theme

- `web/src/theme.js` — `getThemePreference` / `resolveTheme` / `toggleTheme` / `initTheme`. Preference `light` | `dark` | `system` in `localStorage` key `fpa-theme`.
- `document.documentElement[data-theme]` drives CSS variables in `web/src/index.css` (surfaces, panels/popovers, danger/error reds, checkerboard, wells). Early boot script in `web/index.html` avoids FOUC.
- Primary / accent-selected buttons use light text; secondary buttons keep theme text color. Destructive hotkeys (Discard, Del, Reset) use `--error` / `--danger-surface`.

## Tags (montage.json)

Montage (`~/Dev/montage`, TouchDesigner player) builds its media library from one `montage.json` per media folder; its scanner and CLI tagger are `bridge/library.py` there (`load_sidecar`, `edit_tags`, `write_json_atomic`). `tags.py` writes the same file so tags added while aligning flow into Montage and on to Resolve. Keep it compatible with `library.py`.

- File: `<sidecar_folder>/montage.json`; `sidecar_folder` is **always the media folder** (`input_folder`), also in a working directory, because Montage's scan reads the sidecar only from the folder that holds the media. This is the one file the GUI writes into a source folder (when tags are edited). v0.5–0.6 wrote it to `.fpa/sets/<set>/`: on core init `tags.move_sidecar(state, media)` merges that file in once (tags united, other keys: the media folder's win), then deletes it (no tags) or keeps it as `montage.json.merged`; an unreadable file on either side leaves both as they are (logged). `Project.fix_extensions` runs the same move first. Files the Aligner keeps in `.fpa/sets/<set>/media/` (duplicates, split parts) have their own `montage.json` there, beside them (`core.tag_folder(path)` / `tag_groups(names)`; `/tags` reads and edits through `tags.folders_tags` / `edit_tags_in`, all or nothing across both files). Up to v0.7 a duplicate's entry went into the media folder's sidecar; core init moves such entries beside the duplicate once (`_move_stray_tags`, `tags.move_keys`), and Work in place moves them back into the folder with the file. Format `{"_meta": {"format": "montage.sidecar", "version": 0}, "tags": [folder tags], "assets": {"<filename>": {"tags": [...], ...}}}`. Keys are plain filenames.
- Tags: lowercase, inner whitespace → `_`, sorted + unique; `( ) & | !` refused (Montage query syntax); input splits on `,` / `;` (Resolve keyword separators). An asset entry left empty is removed; every other key (`sound`, `relations`, `thread`, `note`, `resolve*`, top-level keys) is preserved. Folder-level `tags` are shown read-only (dashed chips), never edited here.
- Writes: atomic (`.montage.json.tmp<pid>` in the same folder → `os.replace`), `indent=1, sort_keys=True`; only when a tag set changed; one module lock serialises edits.
- `write_sidecar` stamps `_meta.written_by` (`"Focal Point Aligner <version>"`) and `_meta.written_at` (local ISO with offset) on every write (v0.6.2); another tool's `_written_by` / other keys stay.
- Version (v0.6.4): `write_sidecar` refuses another major version or `_meta.format` (`write_refusal`, `SidecarError`; `check_sidecar` too, so renames stop first); `folder_tags` then answers `available: false` with the tags still listed (read-only). A newer minor is written keeping its version and every key.
- `tags` given as one text (folder or asset, Montage's `library._tag_list` accepts it): read as one tag (`_tag_list`, Montage's `clean_tag` form), written back as a list by `write_sidecar` (`_tags_as_lists`).
- Refusals: a sidecar that exists but cannot be read / parsed, or is a Dropbox online-only file (macOS `st_flags & SF_DATALESS 0x40000000`; Windows `st_file_attributes & FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS 0x400000`, v0.6.3; never opened), raises `SidecarError`: `GET /tags` answers `available: false` + `error`, `POST /tags` answers **409** and nothing is written (replacing it would wipe its tags).
- File operations keep keys in step: `batch.fix_media_extensions` moves entries with `rename_keys` (and refuses the folder, with `error`, when its sidecar is unreadable, so tags are never orphaned); `duplicate_current` copies the entry with `copy_key` (into the copy's own folder) minus the Resolve sync keys (`resolve`, `resolve_sent`, `resolve_stale`). Discard leaves the entry. Merge does not carry sidecars (it does not carry `focal_points.json` either).
- Vocabulary (autocomplete): this folder's file + folder tags plus Montage's library index `assets[].tags` (without tags containing `:` and `offline` / `discarded`), cached per mtime. Index path: env `FPA_MONTAGE_INDEX` > pref `montage_index` > `INDEX` from Montage's `<montage_home>/bridge/paths.py` (`montage_home.index_path`; loaded by path with importlib, never via `sys.path`, cached per file mtime) > `~/Library/Caches/Montage/library/index.json`; empty value disables; missing / online-only / unreadable is skipped silently.
- API: `GET /tags` → `{available, error, folder_tags, files: {name: [tags]}, vocabulary: {tag: count}, sidecar}`; `POST /tags {files, add, remove}` → `{files: {name: [tags]}}` (400 for bad tags / names outside the session, 409 unreadable sidecar). Vite proxies `/tags`.
- UI: `TagStrip` (Original, fixed-height row under the stage, input never moves, chips scroll sideways; Backspace in an empty input removes the last tag), `ArrangeTagsPanel` (popover; chips alphabetical so clicks never land on a reordered chip; `n/N` + **+** for tags on some of the selection), `TagInput` (autocomplete list is absolute; key events stop at the input so Enter / Space / arrows / X / D… never reach the Aligner hotkeys; Esc blurs). Esc on any `useDismissableOpen` popover closes only the popover (it no longer also returns to the opener).
- Tests: `tests/test_tags.py`.

## Phone app (`web/phone.html`, `web/src/phone/`, `web/src/engine/`)

An offline web app for the iPhone (photos and clips): import from Photos, focal (tap / drag / pinch / double-tap next), Preview (Fill / Place, flips, Place presets, snapping), Arrange (slots, Color sort, Reverse, long-press drag, Play), tags, export. No server: everything runs in Safari; data stays in the app until the user exports.

- Build: `npm --prefix web run build:phone` → `web/dist-phone/` (static: `index.html`, `sw.js`, `phone.webmanifest`, icons from `src/phone/static/`). Hosted on GitHub Pages at `https://hazetheai.github.io/focal-point-aligner/`: `.github/workflows/phone-pages.yml` builds and deploys on every push to `main` that touches `web/`. Paths are relative (`base: './'`, manifest `start_url` / `scope` `./`, `sw.js` caches against its own folder), so the same build works at a site's root or in a sub-folder; any HTTPS static host works (`web/netlify.toml` for Netlify, which adds a "Powered by Netlify" badge on its free plan). `vite.config.js` `STANDALONE` builds a page on its own as `index.html` (also `build:phone-check` for the phone check page). Dev: `npm --prefix web run dev` and open `/phone.html` (no service worker in dev).
- iPhone facts it relies on (phone check, iOS 18.7 / Safari 27): Photos picker gives JPEG with rotation applied; IndexedDB holds large blobs; `navigator.storage.persist()` is granted only from the Home Screen (the app asks people to add it); share sheet with files (only straight after a tap: long jobs prepare first, then a **Share** button); WebCodecs H.264 / HEVC encode + decode (for the video phase; an MP4 muxer is still needed).
- Storage (`engine/db.js`, IndexedDB `fpa-phone`): `sets` (desktop-like arrangements of item ids, `order` = active, `current_id`, target size, `default_framing`), `items` (desktop field names: `focal_x/y`, `width/height` oriented, `crop_scale`, `flip_h/v`, `framing`, `place_x/y`, `trim`, `tags`, cached `color`), `files` (original bytes; non-JPEG/PNG/WebP stored as JPEG so the desktop reads them), `thumbs` (512 px JPEG). `phone/store.js` `useSet` edits in memory and writes 400 ms later / on pagehide. Arrangements follow the desktop rules (Original never overwritten; AutoArrange / a change on Original fill the first free slot).
- Engine (UI-free, node-testable): `crop.js` (shared with the desktop), `engine/render.js` (`drawFramed` = `render_framed`: Fill via `computeCrop` under a mirrored context, Place via `computePlaceRect` with `1 − place` on flipped axes, trim respected; source may be a smaller working copy), `engine/color.js` (Color sort, OpenCV-exact 8-bit HSV incl. its saturation table quirks), `engine/tags.js` (`tags.py` rules), `engine/focalJson.js` (`focal_points.json` like `_entry_for` / `save_focal_points`, `_meta.made_on: "phone"`; `montage.json` sidecar), `engine/zip.js` (store-only zip, UTF-8 names).
- Send to Mac: `<Set>.zip` with `<Set>/` + originals + `focal_points.json` + `montage.json` (when tagged) → desktop **Add from phone…** (`Project.import_archive`).
- Pictures: `{set} 0001.jpg|png` at the target size from full-resolution decodes; collage ≤ 4096 px long side; player renders from 2048 px working copies.
- Preview sliders (`phone/sliders.jsx`): **Overlay** −1…1 (left = previous photo, right = next, |v| = opacity, snaps off near 0; sessionStorage `fpa-phone-overlay`, kept while stepping) draws the neighbour with `drawFramed` on a canvas over the frame; **Length** = `hold_frames` (see "Hold length").
- Video (`engine/video.js`, **Mediabunny** + WebCodecs): `{set}.mp4`, one H.264 frame per still (HEVC when H.264 cannot take the size) lasting its hold, variable frame rate (60 fps timescale), every frame a key frame, `fastStart: 'in-memory'`; size = target with long side ≤ 3840, even; Place pictures over black / white. Frames come from full-resolution decodes.
- Clips (`media_kind: 'video'`; desktop rules, see "Video media"): `engine/videoMedia.js` probes with Mediabunny (`probeClip`: frame table = packet timestamps sorted, like `video_frame_times`; display size with rotation; `fps` = frames / covered time) and reads frames by index (`clipReader`: `CanvasSink` at ≤ `maxSide`, `frameAt(n)`, `frames(a, b)`). Items keep the original file (`.mov` / `.mp4` / `.m4v` / `.webm`) plus `fps`, `frame_count`, `duration_ms`, `frame_times`, `in_frame` / `out_frame` / `work_frame`, `keyframes`. `engine/clip.js` ports the core's edits as item patches: `withRange` (= `set_video_range` + `_clamp_keyframes_to_trim`), `upsertKeyframe` (= `add_or_update_keyframe`, first focal seeds In / Out), `setKeyframeEase`, `deleteKeyframe` (not In / Out), `withKeyframePlace` (= `apply_keyframe_place`), `itemAt(item, frame)` (interpolated focal / scale / place), and `editAt(item, frame, patch)`, which every Focal / Preview edit goes through (focal / scale / place → the key at the playhead, nothing outside the trim; framing / flips / trim stay clip-wide). `phone/store.js`: `readerFor` (LRU of 4), `frameBitmap`, `mediaBitmap` / `fullMedia` / `shownItem` (a clip = its work frame), `refreshClipThumb` (thumb = work frame), Color sort samples `in_frame`. UI: `phone/ClipBar.jsx` (bar: drag = playhead, may leave the trim; In / Out / add-remove key / ease chip / Play), `phone/clipHooks.js` (`useClipHead`: inside the trim the head is the work frame; `useFrame`; `useClipPlay` / `playClip` at the clip's own timing). Preview Overlay shows the previous clip's Out / the next clip's In; the Length slider is hidden for clips. Player plays trims. Exports: Pictures → `{set} 000N.mp4` per clip (trim, aligned per frame at full resolution, Place over black / white, each frame lasts until the next); sequence video adds trims at their own timing (`encodeCanvas` without a frame-rate rounding, key frame at each still / clip start); collage uses the work frame. `focalJson.entryFor` writes the desktop's video fields (no `hold_frames`). `engine/zip.js` keeps Blobs as Blobs (CRC in 8 MB chunks), so clips are not copied into memory; still < 4 GB in all. Audio is not carried.
- Shared files: `item.file_id` lets an item use another item's bytes (`db.fileKey(item) = file_id || id`; `getFile(item)`, `addItemRef`); `deleteItems` removes a file only when no other item uses its key. Bitmap caches and clip readers are keyed by file key.
- **Weave** (`phone/WeaveScreen.jsx`, rules in `engine/weave.js`, tiles in `phone/weaveTiles.js`; landscape only, upright shows a turn-the-phone note): a weave is its own set (`store.newWeaveSet(source)`, `set.weave = {source, picks, place, sizes, every, timing}`), opened from Arrange (`onWeave`). Picks `{id, kind: still|run|single, src, a, b, hold}`; a pick's id becomes its item's id. **Done** = `weavePlan` (what to make / patch / drop; a pick whose kind or frame changed gets a new id) → `store.makeWeave` (stills as JPEG via `makeStills` with `weave: {kind:'still', src, a}`; runs = clip items sharing the master's file, `runFields` (= `withRange` + `runKeyframes`: the look at a and b plus keys inside), `from_clip`, named `<stem>__runNNNNN.ext`; singles share the photo's file; masters = `weave_master: true` copies of each clip, in no arrangement) → `useSet.applyWeave` (Original = weave order, other slots keep theirs plus the new ids, `weave.picks = null`; picks are re-derived from items by `picksFromItems`). Full screen = `Player` with `item.still` (an unmade still holds like a picture). The screen's back arrow / **Leave the weave** calls `onClose(false)` (picks stay in `set.weave.picks`; nothing reopens by itself), Done `onClose(true)`; `weave.source_name` labels the set list and title. A pick tapped in Result (`slipId`) can be slipped / trimmed by dragging its box on the lane (`slipZone`); after a Take the playhead sits on `b + 1`. **Patterns** (`kind: 'pattern'`, `{steps: [{src, n}], reps, clock: carry|clock, runout: loop|stop|skip, starts}`; `patternFrames` / `patternPieces` / `flattenPicks` in `engine/weave.js`, capped at `PATTERN_CAP` 300 pieces): one pick in Result, `PatternPanel` + lane stripes (`wv-pstripe`, white `wv-pbox` drags `starts[src]`); `weavePlan` makes them as runs (`piece: true`, so one frame stays a run; ids `<pattern>~<n>~<src>`, so Done again patches instead of re-making), items carry `weave.pattern`, `set.weave.patterns` keeps the rules and `picksFromItems` folds the pieces back into the pattern. Full screen plays the pieces. Weave on a set with weaves lists them (`weavesOf`) with New weave; an empty weave (`emptyWeave`: no items, picks or patterns) is deleted when left and when the set list loads. Send to Mac: masters' bytes once, listed in `discarded` (a working-directory set discards by name), runs as entries without bytes (`from_clip` on a video entry; the desktop import that links them, and td-interop's contract for it, are open in Notion Tool issues).
- Set list (`PhoneApp.jsx`): weaves listed under their source (`weave.source`; `weave.source_name` kept in step with the source's name on load, so a deleted source is still named, `weaveSourceName`); `SetMenu` sheet: rename, **Copy** (`store.copySet`: new item ids sharing files via `file_id`, thumbs copied, pattern ids remapped so pieces stay `<pattern>~<n>~<src>`), **Archive** (`set.archived`, an Archive section at the bottom), Delete.
- Help mode (`phone/helpMode.jsx`): `HelpButton` (?) in each top bar, `HelpLayer` over the app; a tap explains the control under it: `data-help`, else the first `RULES` pattern matching its label; *Right now* = the nearest `data-help-now`, filled by each screen from its state (`setNow`, `homeNow`, the Weave screen's regions, `describePick`). Wrappers with `display: contents` (`.help-region`) carry a region's text without changing the layout. New controls need only a good `title` + `aria-label`; add a rule when the label does not say how it works.
- Thumbnails: `remember` forgets a failed / empty cache entry so the next ask retries; aligned thumbs are drawn two at a time (`limiter`), JPEG for Fill, canvases freed after use (iOS limits canvas memory); weave tiles retry; a reader let go of closes after its queued decodes. Canvases draw at most at 2× pixel density.
- `Player` follows the phone's orientation (`useViewport`; pictures rendered at the screen's long side, bar measured).
- Tests: `tests/test_phone_engine.py` (HSV + Color sort vs `arrange_auto`, tags vs `tags.py`, zip read by `zipfile`, `focal_points.json` loaded by the core, clip frame table vs `video_frame_times` on a VFR clip, keyframe rules vs the core, phone clip entry loaded by the core, weave plan / run keys / split, a weave's focal_points.json loaded by the core). UI checked by hand in a 375×812 viewport (Weave at 844×390).

## Hold length (`hold_frames`)

How long a still stays on screen when a sequence plays, in frames at 60 fps (Montage's rate): per item, optional, 1–600 (`normalize_hold`, `HOLD_RANGE`; JS `web/src/hold.js`). Unset = the player's pace (`PACES`, localStorage `fpa-play-pace`, event `fpa-play-pace`; shared by desktop and phone). Videos ignore it (their trim sets their length).

- Core: stored in the per-item `framing` dict (so it follows reorder / discard / duplicate with it) but never pins `framing`; `hold_of(idx)`, `set_hold(idx, frames|None)` (no preview dirty). `_entry_for` writes `hold_frames` for stills; snapshot images expose `hold_frames`; the export record's `files[]` carry it. API: `POST /framing {index, hold_frames}` / `{clear_hold: true}`.
- Desktop: Preview toolbar `HoldControl.jsx` (hourglass, slider over `HOLD_STEPS`, value button resets to the pace; saves 250 ms after the slider settles, and on leaving the picture); Arrange thumbs show `.thumb-hold-badge`; `SequencePlayer` waits `holdMs(image, pace)`.
- Phone: Preview **Length** slider, Arrange `.cell-hold` badge, Player and Video use `holdMs`; `focalJson.entryFor` writes `hold_frames`.
- Montage does not read it yet (its own repo).
- Tests: `tests/test_hold.py`, `tests/test_phone_engine.py` (round trip).

## Montage link

Montage-facing pieces besides `focal_points.json` / `montage.json`. Both tools still work alone: none of this is required by either.

- **Export record** `fpa_export.json` (`EXPORT_RECORD`) in the export folder, written atomically at the end of `export_aligned` (`write_export_record`): `{_meta: {format: "fpa.export", version: 1, exported}, source_folder, focal_points, target_width, target_height (as exported; swapped for portrait), orientation, arrangement, order: [names], files: [{file, index, source, source_path, kind, framing, in_frame/out_frame/fps for videos}]}`. Additive in v0.6.2 (format stays version 1): `_meta.written_by` / `_meta.written_at`, portable forms `source_folder_rel` / `source_folder_dropbox`, `focal_points_rel` / `focal_points_dropbox`, `files[].source_path_rel` / `source_path_dropbox` (relative to the export folder, `/` separators; `dropbox://<path inside Dropbox>` only inside Dropbox; readers prefer relative, then dropbox://, then absolute: `provenance.resolve_stored`), and `content_hash` (`export_content_hash(orientation)`: sha256 over the target size and each focal item's position, name and entry without timestamp / picture size / auto_center / work_frame). It tells a reader which original each `{i:04d}.*` came from without guessing from the current order. `export_status()` → `{current, reason: missing|order|content|None}`; `export_matches_order()` = `current` (same order and, for records with `content_hash`, same focal points / settings; older records: order only). Export also deletes numbered files (`_EXPORT_NAME`) it did not write this time (left over from a longer or differently framed export; in a folder other than the set's own only those its record lists, `_own_exports`); other files stay. **A stopped export** (`_export_into`, helpers in `in_place.py`): every item is rendered into `.fpa_export/` in the export folder (hidden: Montage skips it), then all are renamed into place and the record is written last, so a run stopped while rendering, or a full disk (`RuntimeError`, nothing exported), leaves the export of before as it was. From the first rename until every file is there, `.fpa_export/.placing` exists (`in_place.export_unfinished`): the set does not count as exported (`batch._has_export`), `export_status()` says `missing`, Merge takes the originals. An item that fails, or a file another program has open on Windows (reported, the earlier one stays), keeps the marker. The next export clears what is left. One export per folder at a time (`folder_lock`). Not written in place (the media folder itself is the result).
- **Open in Montage** (`montage_link.py`, UI-free): `montage_root(prefs)` = `montage_home.home(prefs)` (env `FPA_MONTAGE_ROOT` > pref `montage_home` > older pref `montage_root` > `montage_home.default_home()`: `~/Dev/montage`; on Windows the first of `~/Dev/montage` / `C:\Dev\montage` (`DRIVE_HOME`) that exists, v0.6.3; empty disables), valid only with `bridge/webui.py`. Montage is a repo of its own (`~/Dev/montage`) with its cache in `~/Library/Caches/Montage`; it reads every `montage.json` the Aligner writes and writes none itself. Check setup shows a **Montage** line (`montage_home`, ok when absent: optional). `find_webui(root)` probes `GET /api/info` on 9890–9899 (prefers the matching `root`); `start_webui(root)` starts `bridge/webui.py --port 9890` detached (`start_new_session`; Windows: `CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW`) with Montage's `.venv` Python, log `montage_webui_from_fpa.log` in the temp folder. `folder_for(...)` picks the folder Montage can link to the focal data: Montage's `find_workdir` only checks the folder and its parent for `.fpa/sets`, so a plain folder or a set inside the workdir is passed as is, an external set as `<workdir>/<set>_aligned` when it has exports (Montage maps them back to the originals for `use=source`), else as is with a note (Montage then plays by file name). `make_url` → `http://127.0.0.1:<port>/#/make/cut?folder=…&use=…&name=…[&arrangement=…]` (Montage's RouteForm fills fields from the hash query; `name` via `sequence_name`, Montage's `^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$`; Montage's Host check needs `127.0.0.1` / `localhost`).
- API: `GET /montage` → `{available, root, port}`; `POST /montage/open {arrangement?}` (default the active slot) → `{url, port, started, use, note}`, opens the URL with `webbrowser`. `use = "aligned"` when not in place and `export_matches_order()`, else `"source"` (Montage crops the originals itself, as Fill: `note` says to export first when Place items exist, or that the export is stale: older than this order, or than the focal / settings edits). 404 without Montage, 502 when its web UI does not start. Vite proxies `/montage`.
- UI: Arrange toolbar **Play the sequence** (`SequencePlayer.jsx`: full-screen overlay, aligned previews in the current order fetched once into object URLs, 4 at a time nearest first; paces 6f / 12f / ½ s / 1 s / 2 s, pref `fpa-play-pace`; Space / ← → / Esc in a window capture listener so no key reaches the Aligner; closing goes to the picture shown) and **Open in Montage** (shown only when `GET /montage` says available; also in the export-done row). Outcome note is a neutral `.toast.info` that clears after 9 s.
- Montage-side work not done here (its own repo): read `fpa_export.json`, scan `.fpa/sets/<set>/media`, Place / trim in unbaked crops, label slots from `arrangement_methods`, use `original_names`.
- Tests: `tests/test_montage_link.py`.

## AutoArrange & history

- `arrange_auto.py`: color (HSV white/gray/black + hue buckets; HSV from `bgr_to_hsv8`, OpenCV's 8-bit tables as the Mac's build has them, not `cv2.cvtColor`: x86 builds round six saturation entries the other way, so the PC sorted differently; the phone's `color.js` uses the same tables), depth (ONNX Runtime CPU + Depth-Anything ONNX cached in `.fpa_models/`), lead ORB match (uses **selected** image as lead), faces (YuNet / `FaceDetectorYN`, L→R by face center).
- Reverse (`POST /arrange/reverse`) flips the current order and updates the **active** slot in place — does not create a new preset. Session exposes `arrangement_reversed` so the Reverse control stays lit for that slot until reversed again (or a new AutoArrange overwrites the slot).
- Depth AutoArrange is near→far only; use Reverse for far→near. Lead match uses the **selected** thumbnail (hover Lead to pulse its border).
- Arrange: Cmd/Ctrl-click and Shift-click select multiple thumbnails; dragging moves the whole selection as a block.
- `focal_points.json` stores `arrangements` (`original`, `1`…`6`), `arrangement_active`, `arrangement_methods` (per-slot last AutoArrange/manual mode), `arrangement_modified` (true when the user tweaked an AutoArrange slot), and `arrangement_reversed`. Hotkeys `0`–`6` recall; **Backspace** clears the active numeric slot (confirm) and recalls Original. Leaving Arrange / AutoArrange allocate the first free numeric slot; when all are full they overwrite the active numeric slot (or slot `1` when on Original). Original is never overwritten.
- APIs: `POST /arrange/auto` (SSE progress + final session), `/arrange/slot`, `/arrange/recall`, `/arrange/leave`, `/arrange/reverse`, `/arrange/clear`. Arrange AutoArrange icons highlight the method used for the active slot; modified slots keep that method icon and show a `*` (tooltip includes “Modified”).
- `load_image_safely` always returns 8-bit BGR (scales 10/12/16-bit sources) so Arrange aligned previews / export are not near-white.

## Focal clicks (Original tab)

- Left click / drag = pending focal (crosshair + crop overlay); drag moves the crop box with live magnified preview.
- Mouse wheel = grow/shrink the crop box (`crop_scale`, aspect locked). Scroll up zooms in.
- **H** = home: center focal + reset `crop_scale` to `1.0`.
- Double-click or **Enter** = save + advance (`set_focal` then `confirm_and_save`), including current `crop_scale`.
- Switching to Preview with a pending click **saves without advancing** so Preview is the same image.
- Right click = image center as pending (`auto_center`); right **double-click** confirms that center focal and advances.
- **Shift+middle click** = discard current image (also works on Arrange thumbs). Shift required so wheel/MMB zoom is not mis-clicks.
- **G** = rule-of-thirds grid (high-contrast). **I** = composition mask (B&W upload; white = guide). Grid and mask can both be on. Invert / opacity / **Contain|Cover** fit live in the Guides panel.
- Coordinates must come from the **displayed** image (`naturalWidth` / canvas bounding rect), not a stale session size. Python load/probe applies **EXIF orientation** so clicks match `cv2` pixels. OpenCV loads normalize high-bit-depth images to uint8 before crop/preview/export.
- After a click, draw a dim overlay on the photo and fill the requested `compute_crop_frame` box with the effective `compute_crop` sample (Preview-equivalent magnification when the frame would leave the image). White border on that box. No zoom-drag overlay.
- Original stage: show the photo as a visible `<img>`; canvas is a transparent overlay for crosshair/crop only. Do not paint from a `display:none` image (cached loads skip `onLoad` and leave a blank stage).
- Header filename truncates; tabs stay in a fixed center column so layout does not jump between images.
- Image facts **Path**: truncated by default; first click expands full path; second click copies; closing Details resets truncation.

## Stack & tests

- Python 3.x, FastAPI, uvicorn, opencv-python, numpy, pillow, httpx, onnxruntime, send2trash (Work in place), pillow-heif (Add from phone). See `requirements.txt` (no PyQt). System **ffmpeg** required for video split/export (not a pip package).
- Web: Vite + React in `web/` (phone app adds `mediabunny`, MPL-2.0, for MP4 writing). Root `package.json` launches the stack / Tauri.
- Venv lives at `./venv` (gitignored).
- Text files are UTF-8 everywhere: pass `encoding="utf-8"` to every `open` / `read_text` / `write_text` / `subprocess.run(..., text)` (Windows defaults to its ANSI code page; the phone, Montage and DepthSeg write non-ASCII names raw). `tests/test_text_encoding.py`.
- The version lives in `package.json` (also `src-tauri/Cargo.toml`, `tauri.conf.json`, this app's `Cargo.lock` entry); Python reads it through `provenance.app_version()` (the portable pack copies `package.json`).
- Tests: `./venv/bin/python -m pytest tests/ -v`

## Architecture / where things live

| Path | Role |
|------|------|
| `scripts/dev.sh` / `dev.ps1` / `run-dev.mjs` | GUI launcher used by `npm run dev` (Unix / Windows) |
| `scripts/open-app.sh` | Open latest local macOS release `.app` with `FPA_ROOT` |
| `scripts/open-app.ps1` | Open latest Windows release exe with `FPA_ROOT` |
| `scripts/release.sh` | Local unsigned macOS release into `releases/` |
| `scripts/release.ps1` | Local unsigned Windows NSIS copy into `releases/` |
| `scripts/make_help_demo.py` / `capture_help_screens.mjs` | Demo working directory + Help screenshots (`docs/user/img`) |
| `build_macos.sh` | Unsigned Tauri macOS build |
| `scripts/build_windows.ps1` | Unsigned Tauri Windows NSIS build |
| `scripts/pack_windows_portable.ps1` | Portable zip: exe + Python + venv for sharing |
| `docs/user/` | End-user Help guides (Tauri resources + `web/public/docs/user`) |
| `api/app.py` | FastAPI: session, focals, navigate, discard, order, export SSE, media, batch/merge, import, arrange, tags, dialogs |
| `web/src/Opener.jsx` | Working directory + set list, add folders / URLs, merge, fix extensions, import naming |
| `web/src/Aligner.jsx` | Original / Preview / Arrange, AutoArrange, slots, nav dots, hotkeys |
| `web/src/Help.jsx` | In-app Help viewer (Guide / Developer tabs, help level, Check setup) |
| `web/src/HelpTips.jsx` / `helpLevel.js` / `helpText.js` | Help-level tooltips (High / Medium / Low) and their explanations |
| `web/src/Tour.jsx` / `tourSteps.js` | On-screen tour for the Opener and the Aligner |
| `web/src/ExportMode.jsx` / `exportMode.js` | Separate copies / Work in place switch, in-place file names |
| `web/src/theme.js` | Light / dark / system theme preference |
| `web/src/icons.jsx` | Shared icon set (Animator/TDXFrame grid) |
| `web/src/crop.js` | JS port of `compute_crop` / `compute_crop_frame` + keyframe ease/lerp |
| `web/src/presets.js` | Target size ratio + resolution presets |
| `import_download.py` | URL-list download (paste / .txt / folder-of-.txt) + `{name}` list patterns |
| `arrange_auto.py` | Color / depth / lead-match / faces sort helpers |
| `aligner_core.py` | **UI-free core** — state, persistence, crop, discard, reorder, export |
| `batch.py` | **UI-free batch** — discovery, done-detection, `merge_folders()`, `move_aligned_outputs()` |
| `phone_import.py` | **UI-free Add from phone** — phone folder + Downloads scan, HEIC → JPEG, voice folder, ledger |
| `project.py` | **UI-free working directory** — sets, external sources, state dirs, merge / fix in the workdir |
| `tags.py` | **UI-free Montage tags** — `montage.json` read / edit / rename / copy / move, library vocabulary |
| `montage_link.py` | **UI-free Montage link** — find / start Montage's web UI, prefilled Make URL |
| `in_place.py` | **UI-free** — what a stopped Work in place needs to be finished (record, marker, lock), and the marker of a stopped export |
| `provenance.py` | **UI-free** — app version (package.json), `written_by` / `written_at`, relative + `dropbox://` paths, registry status |
| `file_versions.py` | **UI-free** — format-version rule for `focal_points.json` / `montage.json` (accept, newer minor kept, another major never written over) |
| `focal_merge.py` | **UI-free** — `OWN_*_KEYS`, file stamp, three-way merge of `focal_points.json` with another writer's version |
| `interop_registry.py` | Vendored copy of `Dropbox/_software/interop/interop_registry.py` (keep it byte-identical; re-copy when that changes) |
| `montage_home.py` | **UI-free** — where Montage is (`montage_home` pref) and its library index (Montage's `bridge/paths.py`) |
| `api/win_dialogs.py` | Windows folder (Explorer, multi-select) / file pickers for `/dialog/*` |
| `web/src/SequencePlayer.jsx` | Arrange → Play: flip through the aligned sequence |
| `web/src/StillsPanel.jsx`, `web/src/engine/stills.js` | Stills from a clip: desktop popover; rules shared with the phone |
| `web/src/hold.js`, `web/src/HoldControl.jsx` | Per-still hold length + player paces (shared with the phone); Preview slider |
| `web/phone.html`, `web/src/phone/` | Phone app (iPhone web app, photos and clips; see "Phone app") |
| `web/src/engine/` | **UI-free JS engine** for the phone: render, Color sort, tags, focal JSON, zip, IndexedDB |
| `cli.py` / `focalpoint` | CLI over the core |
| `src-tauri/` | Tauri 2 shell (macOS + Windows; spawns FastAPI from project venv) |

## Core state (`FocalPointAlignerCore`)

- `image_files: list[Path]` — export order. **Order lives here; files on disk stay as-is.**
- `focal_points: dict[int, tuple]` — index → `(fx, fy)` in **oriented** original pixels (EXIF applied).
- `completed: set[int]`, `auto_center_flags`, `image_dimensions`, `preview_dirty`.
- `discarded: set[str]` — filenames.
- `current_idx: int` — shared across Original / Preview / Arrange. Tab switches must not change it.
- Saves (`save_focal_points`) come from the request thread and preview threads: serialised by `_save_lock`, each writer has its own temp file (`.focal_points.json.tmp<pid>-<thread>`) before `os.replace`.
- `json_path` = `<state_folder>/focal_points.json` (`state_folder` defaults to `input_folder`; migrates from `<output_folder>/focal_points.json` once if needed, plain sessions only). Export cleanup does **not** delete it.
- `framing: dict[int, dict]` (framing / place_x / place_y / trim per index; remapped with every other index dict), `default_framing`, `discarded_entries`.
- Session images also expose `bytes`, `dpi`, `format`, `mode`, `megapixels`, `auto_center`, `focal_at_center`, `crop_scale`, `flip_h`, `flip_v`, `media_kind`, and for videos `fps` / `frame_count` / `duration_ms` / `in_frame` / `out_frame` / `work_frame` / `keyframes`.

### Persistence (`focal_points.json`)

- Focals keyed by **filename** (`focal_x`, `focal_y`, `original_width/height`, `auto_center`, `crop_scale`, `flip_h`, `flip_v`, `timestamp`; optional `framing`, `place_x` / `place_y` (Place only), `trim`, `hold_frames`, `from_clip` / `from_frame` (stills from a clip); videos also `in_frame` / `out_frame` / `work_frame` / `media_kind` / `keyframes`). Legacy single-focal videos migrate to In/Out keyframes on load. Entries of discarded files stay (for Restore) but are not in `order`.
- Top-level: `discarded`, `order` (filenames), `current_idx`, `alignment_mode`, `preview_state`, `_meta` (`version`, `target_width/height`, optional `source_folder`, `default_framing`), `arrangements`, `arrangement_active`, `arrangement_methods`, `arrangement_reversed`.
- `load_focal_points()` re-applies `order` via `_reorder_files_by_names()`.
- Keys other tools write are kept (v0.6.1): unknown `_`-prefixed top-level keys (DepthSeg's `_depthseg_focus`), unknown `_meta` keys and unknown per-file keys are remembered at load (`foreign_top`, `foreign_meta`, `foreign_entry`) and merged back under the rebuilt data on save. `OWN_META_KEYS` / `OWN_ENTRY_KEYS` in `aligner_core.py` list what this app writes; add a key there when the app starts writing it.
- Written by (v0.6.2): `_meta.written_by` / `_meta.written_at` on every save; for state kept apart from the media also `_meta.source_folder_rel` (relative to the state folder) / `_meta.source_folder_dropbox`. Entries of files not in the folder that carry another tool's keys are kept (`foreign_orphans`).
- Another writer (v0.6.2, `_merge_external_change`): the core keeps the file's stamp (inode, mtime_ns, size; `focal_merge.file_stamp`) and content from its last read / write (`_disk_stamp`, `_disk_data`). A save that finds another stamp re-reads the file and merges (`merge_focal_data`, `top="ours"`): entries this session did not edit take the other writer's version and are applied to the session (`_apply_external`), entries it edited keep its own keys plus the other writer's foreign keys, other tools' top-level / `_meta` keys are kept, own top-level keys (order, arrangements, discarded…) stay this session's (reported as `kept`). An unreadable file is copied to `focal_points.json.external-<time>` first. A file that is locked for a moment (Windows refuses to open or replace one that is open elsewhere, also in our own preview threads) is tried again for under a second (`focal_merge.read_when_free` / `replace_when_free`; the core's save merges again before each try), and everything here that rewrites the file holds `focal_merge.WRITE_LOCK` from reading it to replacing it: use these for this file, never read a `PermissionError` as "empty". A session that could not read it at load has no `_disk_stamp`, so its first save merges. Logged; `external_merge {n, at, text, writer, taken, conflicts, kept}` in the snapshot, shown by the Aligner as an info toast.
- Format version (v0.6.4, `file_versions.check("fpa.focal", data)`, the td-interop contracts' rule, same as `contract_check.version_check`): read on load and again when another program changed the file. A newer minor (`2.3`) is read, its version kept on save (`_file_version`), `version_note` in the snapshot; another major version / not a version: read as far as it goes but never written (`write_refused` in the snapshot, Aligner header **Read-only** badge + note; saves are skipped, `export_in_place` refuses, `batch.focal_json_refusal` stops Fix extensions for that folder, `Project._refresh_from_source` leaves the working copy, the CLI's writing commands exit 2 with the reason).
- Data files are left out of a folder (v0.6.1, `data_files.py`): names matching the folder's `montage.json` `skip` globs, and assets of a `depthseg_manifest.json` (up to three folders up) whose `role` is not `picture` or `matte` (DepthSeg's `distance.mp4`, `velocity_*.mp4`).
- AutoArrange Depth: Depth-Anything-V2 gives inverse depth (higher = nearer), so near → far sorts descending (fixed in v0.6.1; it ran backwards before).
- Thumbs/previews: `<input>/.fpa_cache/` keyed by **filename** with its ending, date and size (`_cache_name`), not index (reorder must not reuse the wrong JPEG); a preview's name also carries a hash of all it is made from (`preview_path`), so one from before an edit is never shown. Media URLs should cache-bust with `?n=<filename>`.
### Montage reads `focal_points.json`

Montage (TouchDesigner player, `~/Dev/montage`; `MontageEngine.py` `source_rect` / `_fpa_crop` / `focal_at`, tests in `bridge/tests/test_engine.py`) rebuilds the crop at play time. Keep these stable or change Montage too:
- `order` (export index = position), `discarded`, `arrangements` / `arrangement_active`
- per file: `focal_x`, `focal_y`, `original_width`, `original_height`, `crop_scale`, `flip_h`, `flip_v`, `media_kind`; optional `hold_frames` (stills; not read by Montage yet)
- videos: `fps` (average rate), `frame_count`, `in_frame` / `out_frame` (inclusive, decode-order indices), `keyframes` (`frame`, `focal_x`, `focal_y`, `crop_scale`, `ease` from that key to the next; keys outside in..out ignored, focal held before first / after last)
- crop rule: `compute_crop` / `render_aligned` (centred on focal, cover × crop_scale, zoom in until it fits, whole-pixel crop, Lanczos resize; flips applied first, focal mirrored by `transform_focal_for_flips`)
- Place (new; Montage does not read these yet, its baked exports work): `framing`, `place_x` / `place_y` (also per keyframe), `trim`, `_meta.default_framing`, rule `compute_place_rect` / `render_placed` (out-of-picture pixels transparent). Exports `.png` / `.mov` already match Montage's `EXPORT_NAME_RE`.
- Working directory: state is `<workdir>/.fpa/sets/<set>/focal_points.json`; `montage.json` is in the media folder; media are found through `_meta.source_folder` (absent = the JSON's own folder). Duplicates and split parts live in `.fpa/sets/<set>/media/` (Montage does not scan there yet).
- `<set>_aligned/fpa_export.json`: see "Montage link".

- `config.json` at repo root: opener prefs (`mode`, paths, target size, `import_name_pattern`, etc.). Gitignored.

## Arrange / reorder invariants

1. **`apply_arrange_order(order)`** takes `new_position → old_index`, requires `len(order) == len(image_files)`, returns `False` on mismatch.
2. After a successful reorder, **`current_idx` must follow the same file** (`old_to_new[old_current]`). Silent slot-stay was a bug: Original/Preview showed a different image.
3. **Export order == `image_files` order.** Slot `i` is `image_files[i]` with `focal_points[i]`.
4. **Discards** move the file to `<input>/discarded/` and compact all index dicts (no gaps).
5. Web Arrange uses **filename** as the dnd-kit id (indices remapped 0..n-1 after save). Optimistic reorder then `POST /order`.

## Keyboard

`Enter` save+next (Original) / commit draft (Preview when dirty) · `Space` skip (Original) / play·pause (Preview video) · `←→` navigate (no wrap) · `X` / **Shift+MMB** discard · `D` duplicate (Original) · `T` tag input (Original) / Tags popover (Arrange) · `F` Fill ↔ Place (Original, Preview) · `N` neighbours beside / above & below / off (Original, Preview) · `K` trim tool (Original, Place only) · `Del` clear focal (images) / clear all keyframes (videos) · `P` preview · `O` orientation · `A` arrange · `H` home focal+scale · `G` grid · `I` mask · `R` reset · `E` export · `Esc` set list / next set · Preview `<` / `,` previous neighbor · `>` / `.` next neighbor (clamped) · Arrange `0`–`6` slots · `C` compare slots · Alt while dragging in Place = no snapping.

Hotkey chips are **tab-scoped**: Original shows save/duplicate/tag/framing (F)/neighbours (N)/trim (K, Place)/grid/mask/home; Preview shows Enter·Commit (when draft dirty and not comparing), Space·Play/Pause (videos), Compare (C), `<`/`>` neighbor, F and N; Arrange shows slot digits and T·Tags. Keys that are not shown for the current tab do nothing. Discard / Del / Reset use `.hotkey.danger` styling.
Preview can toggle **Wrap** so ←→ loop the list; with Wrap off, navigation stops at the ends.

Mouse on Original: left click/drag pending · wheel crop size · left double save+next · right click center pending · right double center save+next · Shift+middle discard · **H** home.

Reorder only on the Arrange tab (drag thumbs); `[`/`]` are not global reorder shortcuts.

Mouse on Preview: left-drag pan focal · middle-drag or wheel zoom · Flip X (upside down) / Flip Y (left ↔ right) · Compare / Commit (Enter) for fine-tune. Stored as `flip_v` / `flip_h` respectively (axis of reflection). Preview draw transforms focal into flipped space and samples the unflipped bitmap. Pan/zoom bakes edge-forced magnification into `crop_scale` so returning to center keeps that zoom; `MIN_CROP_SCALE` is `0.05` (~20× vs base).

## Image-size framing (crop math)

- `compute_crop_frame(...)` — requested target-aspect box centered on the focal for the Original overlay; grows/shrinks with `crop_scale` and **may extend past the photo edges**.
- `compute_crop(...)` — effective in-bounds sample for Preview/export. Always centered on the focal; when the requested frame would leave the image, uses the largest centered fit and upscales (never slides along an edge). Large sources default to a 1:1 target crop at `crop_scale=1`; small or edge focals scale up as needed (`MIN_CROP_SCALE`…`MAX_CROP_SCALE`). Preview interaction uses `bake_crop_scale` / `bakeCropScale` so that edge-forced `s_eff` is written back into `crop_scale`.
 - Source ≥ target and focal centered: **1:1** crop of `(target_w, target_h)`.
 - Source smaller, or focal near an edge: scale up enough to **cover** and keep the focal centered.
- `render_aligned()` crops that rect and resizes to the target. No blur-fill, no max-zoom overlay.
- After a focal is pending or saved, Original fills the **requested** crop box with the effective sample (magnified Preview-equivalent when the frame extends past the photo), dims the rest of the photo, and strokes a white border.
- Per-image `crop_scale` is stored in `focal_points.json` / session snapshot alongside the focal. Leaving an image (nav, tab switch, arrange select) flushes pending Original / Preview crop changes so the next image starts at its own scale (default `1.0` until altered) and returning restores that image’s saved scale.
- `ensure_preview_for_current` / Arrange aligned thumbs may render with a display-only center when unset, but must **not** write `focal_points` / `auto_center_flags`.
- `max_zoom` remains on the API/config for compatibility; framing uses `crop_scale` instead.
- Tests: `tests/test_crop_math.py` (including “focal lands at output center” and crop_scale grow/shrink).

## Pagination

- Pages of **10** images. Page chips first, then the 10 dots for the current page.
- Dot states (square): unset (gray), focal set (green), center/default focal (gray with green core), current (amber).
- Dots and page chips sit in the center column of the action bar (hidden on Arrange).
- Center = `auto_center` or `focal_at_center` (focal within 1px of image center).

## Tab / selection sync

- One `current_idx` for Original, Preview, Arrange, nav dots, discard.
- Arrow keys do not wrap on any tab (stops at ends). Preview wrap was making tabs feel “on a different image”.
- Nav dots / pagination are hidden on the Arrange tab (thumbnails are the navigator).
- Discard (`POST /discard?index=`) uses that index; all lists compact together.

## Batch mode (legacy API / CLI)

The GUI uses the working directory; these rules still hold for `/batch*` and the CLI.

- Opener `mode` `"single"` / `"batch"` in `config.json` (no longer used by the GUI).
- Auto-advance: next pending subfolder whose `<sub>_aligned` does **not** already contain images.
- Do not loop on escaped batches: skip folders already opened this session; Esc without export leaves the folder pending (focals survive in that folder’s `focal_points.json`).
- Merge (`batch.merge_folders`) prefixes `<source>_`; `delete_sources=True` only after success.
- Move aligned: `<sub>_aligned` → sibling `<root>_aligned`.
- List shows image-bearing subfolders including `*_aligned` (`done=True`); auto-advance never re-opens those.

## Testing

- `tests/test_cli.py` — CLI subprocess (venv Python).
- `tests/test_crop_math.py` — crop / render_aligned.
- `tests/test_api.py` — FastAPI session, media, export, navigate no-op at ends, `/diagnostics` checks, `/health` pid/root, engine exits with its parent (`FPA_PARENT_PID`).
- `tests/test_core_io.py` — header probe, EXIF size, filename-keyed cache, confirm does not write full-res.
- `tests/test_batch.py` — discovery, merge, move-aligned.
- `tests/test_arrange_order.py` — discard → reorder → persist; **current_idx follows the file**.
- `tests/test_presets_import_arrange.py` — size retarget, import SSE, list naming patterns, AutoArrange SSE, reverse lit state.
- `tests/test_video_media.py` — mixed discovery, video JSON fields, frame extract, trim/split, MP4 export (skips when ffmpeg missing).
- `tests/test_keyframes.py` — ease/lerp, keyframe seed/persist, trim clamp, AutoArrange uses `in_frame`, `.hap` extension.
- `tests/test_vfr_frames.py` — builds a VFR clip; frame n is the n-th decoded frame for extract / iterate / ffmpeg pipe / MP4 export; `fps` is the average rate (skips without ffmpeg).
- `tests/test_extensions.py` — content sniffing, downloads named from contents, fix-extensions keeps focals, tree skips `_aligned`, API endpoint.
- `tests/test_tags.py` — `montage.json` format, other keys preserved, atomic write, refuses unreadable / online-only, rename + duplicate key moves, vocabulary + index path override, `/tags` routes.
- `tests/test_project.py` — workdir sets, naming / expand, originals byte-identical through focal / duplicate / discard / restore / export, focal data copied in, `/workdir` API.
- `tests/test_montage_link.py` — tags beside the media + one-time merge from the state folder, duplicate tags beside the duplicate (mixed edits all or nothing, stray entries moved once, `/tags`), export record + stale numbered files removed, `export_matches_order`, `make_url` / `sequence_name` / `montage_root` / index from Montage's `paths.py`, `/montage` routes (web UI and browser monkeypatched).
- `tests/test_phone_import.py` — Add from phone: stored zip → in-workdir set, files byte-identical, opens through `core_config` with the phone's focals / order / arrangements / framing, tags readable beside the media, name clashes (`-2`, leftover state / export dirs), root-level files use the zip stem, deeper folders skipped, `..` / absolute / symlink members refuse the zip and write nothing, no media / not a zip / damaged member leave nothing, safe set names, `/workdir/import-archive`.
- `tests/test_hold.py` — `hold_frames`: normalise, persists without pinning framing, follows reorder, `/framing` set / clear, export record.
- `tests/test_interop.py` — v0.6.2 round: registry status / `/diagnostics` (fake Dropbox via `INTEROP_DROPBOX`, never fails without one), portable pack lists the new modules, `montage_home` pref via `/prefs`, export stale by content (old records by order), merge with a file another program changed (their entries / keys kept, conflicts, unreadable file copied aside), portable paths + `resolve_stored`, `written_by` in all three files, working copy refreshed / flagged / merged on open.
- `tests/test_pages.py` — the desktop and phone pages in headless Chrome or Edge: saving on leaving / reload / fast keys, failed and unanswered requests, phone storage, Undo, the service worker. Scenarios are in `tests/pages/{desktop,phone,offline}.mjs`; `run.mjs` runs them side by side in one browser (about 20 s). A new scenario waits for something on the page or in storage, never for a fixed time. `SLOW=6` = as on a computer six times slower (needs node, `web/node_modules`, Chrome or Edge).
- `tests/test_phone_engine.py` — phone engine vs Python: OpenCV HSV / Color sort, tag rules, zip, `focal_points.json` loaded by the core, clip frame table / keyframe rules / clip entry, stills frames / holds / placement / thread name, phone stills loaded by the core (needs node; clips need ffmpeg).
- `tests/test_video_stills.py` — stills from a VFR clip: frame numbers, focal / zoom / place / flips / trim at the frame, holds, every placement, overlapping sections, step and count, quick action + Undo, thread key (and Montage's scan reading it), arrangement slots, tags, keep / set aside, reload, source folder byte-identical, plain-folder session, Work in place, the 300 limit, Cancel, `/video/stills` SSE + undo, strict contracts.
- `tests/test_text_encoding.py` — UTF-8 `focal_points.json` with non-ASCII names from other tools loads / merges / exports on Windows too; `fpa_project.json` likewise.
- `tests/test_contracts.py` — td-interop contracts (copy in `tests/contracts/`: `contract_check.py`, `schemas/`, `samples/`; re-copy when td-interop changes): what the Aligner writes validates strictly, it reads every sample and keeps other tools' keys, versions.
- `tests/test_file_versions.py` — version rule = `contract_check.version_check`; newer minor kept; another major read but never written (save, merge, in place, Fix extensions, working copy refresh, CLI); one-text tags read and written back as lists; sidecar of another major read-only.
- `tests/test_export_stopped.py` — an export killed before each of its file operations: no half file, the one before kept, not "exported" until whole; a file in use, a full disk, two exports at once.
- `tests/test_in_place.py` — work in place: numbered names in Arrange order, originals / discards to a fake Trash, kept items renamed only, tags follow, renumber without stacking, untrashable original kept, unfinished staging refused, `/workdir/mode` + `/export {mode}`.
- `tests/test_place_math.py` — place rect = Fill frame at 0.5, focal lands at place, Fit / 1:1 / trim / alpha, keyframe place, PNG export + persistence, default framing, `/framing`, Python ↔ `crop.js` parity (node).
- `tests/test_video_media.py::test_export_place_video_is_hap_alpha` — HAP Alpha `.mov` (`Hap5`, clear canvas).
- Run: `./venv/bin/python -m pytest tests/ -v`

## Building

- Dev GUI: `npm run dev`
- Tauri window: `npm run desktop`
- Tauri build (unsigned): macOS `./build_macos.sh` / `npm run build`; Windows `.\scripts\build_windows.ps1`
- Local release pipeline (artifacts in gitignored `releases/`, no remote publish):
  - Once (macOS): `./scripts/install-git-hooks.sh` and keep a local `release` branch
  - Ship macOS: `git checkout release && git merge main` (post-merge runs `scripts/release.sh`)
  - Or: `npm run release` / `./scripts/release.sh [--bump patch]`
  - Ship Windows: `.\scripts\release.ps1`
  - Open: `./scripts/open-app.sh` or `.\scripts\open-app.ps1` (prefers `releases/latest`)
  - Docs: `docs/LOCAL_RELEASES.md`; end-user Help: `docs/user/`

## Conventions

- Crop/reorder/export logic stays in `aligner_core.py` (no React).
- Prefer remapping index dicts from filenames after discard/reorder over ad-hoc UI rebuilds.
- Keep Original / Preview / Arrange on the same `current_idx`.
- Preview/media generation must not invent saved focals for unset images.
- Do not reintroduce a PyQt GUI or PyInstaller packaging.
