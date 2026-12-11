"""Working directory ("project") for the Focal Point Aligner - UI-free.

A working directory holds every output and every piece of focal data. Its sets are
the media subfolders inside it (for example URL imports) plus folders added from
anywhere else, which are only referenced and never written to.

Layout::

    <workdir>/
      fpa_project.json          {"mode": "copy"|"in_place", "sources": [{name, path, added}]}
      <set>_aligned/            exports
      .fpa/sets/<set>/          focal_points.json, .fpa_cache/, media/
      <folder>/                 in-workdir sets (URL and phone imports land here)

Mode ``copy`` (default) never writes a set's folder. Mode ``in_place`` (an archive) makes
export replace each set's media in its own folder, numbered ``0000_name`` in the chosen
order, with replaced originals and discards moved to the Trash.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import uuid
import zipfile
import zlib
from datetime import datetime
from pathlib import Path

import tags as montage_tags
from data_files import data_file_filter
from batch import (
    MEDIA_EXTENSIONS,
    _contains_media,
    _rename_in_focal_json,
    fix_media_extensions,
    merge_folders,
)

PROJECT_FILE = "fpa_project.json"
STATE_DIR = ".fpa"
# Copied from a newly added folder. montage.json is not: tags stay in the media folder,
# where Montage reads them (the core edits that file).
STATE_FILES = ("focal_points.json",)
MODES = ("copy", "in_place")
# A set sent from the phone app ("Send to Mac"): <Set name>.zip holding <Set name>/ with the
# photos, focal_points.json and optional montage.json. Only these are taken from an archive.
ARCHIVE_STATE_FILES = ("focal_points.json", "montage.json")
ARCHIVE_TMP_PREFIX = ".fpa-import-"
_JUNK_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
_UNSAFE_NAME = re.compile(r'[\x00-\x1f/\\:*?"<>|]')


def _media_files(folder: Path):
    try:
        is_data = data_file_filter(folder)
        return [f for f in folder.iterdir()
                if f.is_file() and f.suffix.lower() in MEDIA_EXTENSIONS and not is_data(f.name)]
    except OSError:
        return []


def _is_set_candidate(path: Path) -> bool:
    name = path.name
    return (
        path.is_dir()
        and not name.startswith(".")
        and not name.lower().endswith("_aligned")
        and name != "discarded"
        and "_preview_" not in name
    )


def media_subfolders(folder: Path):
    """``folder`` itself when it has loose media, then each media subfolder (sorted)."""
    folder = Path(folder)
    out = []
    if _contains_media(folder):
        out.append(folder)
    try:
        subs = sorted(p for p in folder.iterdir() if _is_set_candidate(p))
    except OSError:
        subs = []
    out.extend(s for s in subs if _contains_media(s))
    return out


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _archive_set_name(raw: str) -> str:
    """A plain folder name for a set from an archive's top folder (or file stem) that the set
    list will show: no separators, not hidden, not ``*_aligned`` / ``discarded`` / ``_preview_``."""
    name = _UNSAFE_NAME.sub("_", raw or "").strip().lstrip(".").strip()
    if name.lower().endswith("_aligned"):
        name = name[: -len("_aligned")].strip()
    name = name.replace("_preview_", "_preview-")
    if name.lower() == "discarded":
        name = f"{name}-set"
    return name[:120].strip() or "phone"


def _archive_members(zf: zipfile.ZipFile, stem: str, label: str):
    """Pick the files to extract from a phone archive.

    Returns ``(set name, [(ZipInfo, file name)], [skipped names])``. The files are the ones
    directly inside the single top folder (or at the root when there is none, named after the
    archive): media plus focal_points.json / montage.json. macOS junk is ignored; deeper
    folders and other files are skipped. Absolute paths, ``..`` and symlinks refuse the archive.
    """
    files = []
    for info in zf.infolist():
        raw = info.filename.replace("\\", "/")
        if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
            raise ValueError(f"{label} contains an absolute path ({info.filename}); nothing was imported")
        parts = [p for p in raw.split("/") if p not in ("", ".")]
        if ".." in parts:
            raise ValueError(f"{label} contains a path outside its folder ({info.filename}); nothing was imported")
        if not parts or parts[0] == "__MACOSX":
            continue
        if any(p in _JUNK_NAMES or p.startswith("._") for p in parts):
            continue
        if stat.S_ISLNK(info.external_attr >> 16):
            raise ValueError(f"{label} contains a link ({info.filename}); nothing was imported")
        if info.is_dir() or raw.endswith("/"):
            continue
        files.append((info, parts))

    tops = {parts[0] for _, parts in files}
    if len(tops) == 1 and all(len(parts) > 1 for _, parts in files):
        set_name, depth = next(iter(tops)), 2
    else:
        set_name, depth = stem, 1

    take, skipped, seen = [], [], set()
    for info, parts in files:
        fname = parts[-1]
        ext = Path(fname).suffix.lower()
        wanted = fname in ARCHIVE_STATE_FILES or ext in MEDIA_EXTENSIONS
        if (
            len(parts) != depth
            or not wanted
            or fname.startswith(".")
            or _UNSAFE_NAME.search(fname)
            or fname.lower() in seen
        ):
            skipped.append("/".join(parts[depth - 1:]))
            continue
        seen.add(fname.lower())
        take.append((info, fname))
    return set_name, take, skipped


class Project:
    def __init__(self, workdir):
        self.workdir = Path(workdir).expanduser().resolve()
        if self.workdir.exists() and not self.workdir.is_dir():
            raise ValueError(f"Not a folder: {self.workdir}")
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.path = self.workdir / PROJECT_FILE
        data = _read_json(self.path)
        self.sources = [
            s for s in data.get("sources", [])
            if isinstance(s, dict) and s.get("name") and s.get("path")
        ]
        self.mode = data.get("mode") if data.get("mode") in MODES else "copy"

    # ---------- persistence ----------

    def save(self):
        data = {"version": 1, "mode": self.mode, "sources": self.sources}
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, self.path)

    def set_mode(self, mode: str):
        if mode not in MODES:
            raise ValueError(f"Unknown mode {mode!r} (use copy or in_place)")
        if mode != self.mode:
            self.mode = mode
            self.save()

    @property
    def in_place(self) -> bool:
        return self.mode == "in_place"

    # ---------- sets ----------

    def internal_sets(self):
        """Media folders inside the working directory (the directory itself if it has loose media)."""
        out = []
        for folder in media_subfolders(self.workdir):
            out.append({"name": folder.name, "source": folder, "external": False})
        return out

    def sets(self):
        internal = self.internal_sets()
        names = {s["name"] for s in internal}
        out = list(internal)
        for src in self.sources:
            name = src["name"]
            if name in names:  # an in-workdir folder appeared with the same name
                name = self._unique_name(name, names)
            names.add(name)
            out.append({"name": name, "source": Path(src["path"]), "external": True})
        return out

    def get(self, name: str):
        for s in self.sets():
            if s["name"] == name:
                return s
        return None

    def _unique_name(self, base: str, taken) -> str:
        if base not in taken:
            return base
        n = 2
        while f"{base}-{n}" in taken:
            n += 1
        return f"{base}-{n}"

    def state_dir(self, name: str) -> Path:
        return self.workdir / STATE_DIR / "sets" / name

    def output_dir(self, name: str) -> Path:
        return self.workdir / f"{name}_aligned"

    def _inside_workdir(self, path: Path) -> bool:
        try:
            path.relative_to(self.workdir)
            return True
        except ValueError:
            return False

    def add_sources(self, paths, expand: bool = False):
        """Reference folders from anywhere. Returns the list of added set names.

        A folder without loose media but with media subfolders adds each subfolder;
        ``expand`` does that even when the folder also has loose media.
        """
        taken = {s["name"] for s in self.sets()}
        known = {str(Path(s["path"]).resolve()) for s in self.sources}
        added = []
        for raw in paths:
            folder = Path(raw).expanduser().resolve()
            if not folder.is_dir():
                raise ValueError(f"Not a folder: {folder}")
            if self._inside_workdir(folder):
                continue  # already listed as an in-workdir set
            if expand or not _contains_media(folder):
                folders = media_subfolders(folder)
                if not expand:
                    folders = [f for f in folders if f != folder]
            else:
                folders = [folder]
            if not folders:
                raise ValueError(f"No photos or videos in {folder}")
            for f in folders:
                key = str(f)
                if key in known:
                    continue
                name = self._unique_name(f.name, taken)
                taken.add(name)
                known.add(key)
                self.sources.append({
                    "name": name,
                    "path": key,
                    "added": datetime.now().isoformat(timespec="seconds"),
                })
                self._seed_state(name, f)
                added.append(name)
        if added:
            self.save()
        return added

    def remove_source(self, name: str) -> bool:
        """Forget an external folder. Its outputs and focal data stay in the working directory."""
        before = len(self.sources)
        self.sources = [s for s in self.sources if s["name"] != name]
        if len(self.sources) != before:
            self.save()
            return True
        return False

    # ---------- archives (phone app) ----------

    def _taken_names(self) -> set:
        """Lower-cased names a new in-workdir set must not use: set names, anything in the
        workdir, sets with exports (``<name>_aligned*``) and leftover state dirs."""
        taken = {s["name"].lower() for s in self.sets()}
        try:
            for p in self.workdir.iterdir():
                n = p.name.lower()
                taken.add(n)
                cut = n.find("_aligned")
                if cut > 0:
                    taken.add(n[:cut])
        except OSError:
            pass
        sets_root = self.workdir / STATE_DIR / "sets"
        try:
            taken |= {p.name.lower() for p in sets_root.iterdir()}
        except OSError:
            pass
        return taken

    def import_archive(self, zip_path, report: dict | None = None) -> str:
        """Import a set sent from the phone app (a zip) as a new in-workdir set. Returns its name.

        The archive holds one folder ``<Set name>/`` with the photos, focal_points.json and
        an optional montage.json (files at the root use the archive's name). Media and
        montage.json go to ``<workdir>/<name>/`` (``-2``, ``-3`` on a clash; the folder is
        written under a hidden temporary name first, so a failed import leaves nothing);
        focal_points.json becomes the set's state in ``.fpa/sets/<name>/``. ``report`` (when
        given) receives ``media``, ``skipped``, ``focal_points`` and ``tags``.
        """
        path = Path(zip_path).expanduser()
        label = path.name
        if not path.is_file():
            raise ValueError(f"Not a file: {path}")
        try:
            zf = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise ValueError(f"{label} is not a zip archive") from e
        with zf:
            base, members, skipped = _archive_members(zf, path.stem, label)
            media = [m for m in members if m[1] not in ARCHIVE_STATE_FILES]
            if not media:
                raise ValueError(f"No photos or videos in {label}")
            taken = self._taken_names()
            base = _archive_set_name(base)
            name, n = base, 2
            while name.lower() in taken:
                name = f"{base}-{n}"
                n += 1
            dest = self.workdir / name
            state = self.state_dir(name)
            tmp = self.workdir / f"{ARCHIVE_TMP_PREFIX}{uuid.uuid4().hex[:12]}"
            tmp.mkdir()
            state_made = False
            try:
                for info, fname in members:
                    target = tmp / fname
                    with zf.open(info) as src, open(target, "xb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)
                    if info.date_time[0] > 1980:  # keep the file's date when the archive has one
                        stamp = datetime(*info.date_time).timestamp()
                        os.utime(target, (stamp, stamp))
                focal = tmp / "focal_points.json"
                data = {}
                if focal.exists():
                    data = _read_json(focal)
                    focal.unlink()  # lives in the state dir, not beside the media
                    if not data:
                        skipped.append("focal_points.json")
                sidecar = tmp / "montage.json"
                if sidecar.exists():
                    try:
                        montage_tags.read_sidecar(tmp)
                    except montage_tags.SidecarError:
                        sidecar.unlink()  # an unusable sidecar would block every tag edit
                        skipped.append("montage.json")
                if dest.exists():
                    raise ValueError(f"{name} appeared in the working directory; try again")
                if data:
                    meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
                    meta["source_folder"] = str(dest)
                    data["_meta"] = meta
                    state.parent.mkdir(parents=True, exist_ok=True)
                    state.mkdir()  # free: the name is not taken by a state dir
                    state_made = True
                    tmp_json = state / ".focal_points.json.import"
                    tmp_json.write_text(json.dumps(data, indent=2))
                    os.replace(tmp_json, state / "focal_points.json")
                os.rename(tmp, dest)
            except (zipfile.BadZipFile, zlib.error, NotImplementedError, RuntimeError, OSError, EOFError) as e:
                shutil.rmtree(tmp, ignore_errors=True)
                if state_made:
                    shutil.rmtree(state, ignore_errors=True)
                raise ValueError(f"Could not import {label}: {e}") from e
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                if state_made:
                    shutil.rmtree(state, ignore_errors=True)
                raise
        if report is not None:
            report.update({
                "name": name,
                "media": len(media),
                "skipped": skipped,
                "focal_points": bool(data),
                "tags": (dest / "montage.json").is_file(),
            })
        return name

    def _seed_state(self, name: str, source: Path):
        """Copy existing focal data from the source once, so earlier work carries over."""
        state = self.state_dir(name)
        for fname in STATE_FILES:
            src = source / fname
            dst = state / fname
            if src.is_file() and not dst.exists():
                state.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

    # ---------- status ----------

    def set_info(self, s: dict) -> dict:
        name = s["name"]
        source = Path(s["source"])
        self._seed_state(name, source)
        state = self.state_dir(name)
        data = _read_json(state / "focal_points.json")
        discarded = set(data.get("discarded") or [])
        media = {f.name for f in _media_files(source)}
        media |= {f.name for f in _media_files(state / "media")}
        media -= discarded
        focal = sum(
            1 for k, v in data.items()
            if k in media and isinstance(v, dict) and "focal_x" in v
        )
        output = self.output_dir(name)
        meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
        in_place_done = bool(meta.get("in_place_exported"))
        exported = in_place_done if self.in_place else (_contains_media(output) or in_place_done)
        if exported:
            status = "exported"
        elif focal:
            status = "in_progress"
        else:
            status = "new"
        return {
            "name": name,
            "source": str(source),
            "external": bool(s["external"]),
            "available": source.is_dir(),
            "media_count": len(media),
            "focal_count": focal,
            "status": status,
            "output": str(source if self.in_place else output),
            "in_place_exported": meta.get("in_place_exported"),
        }

    def list_sets(self):
        return [self.set_info(s) for s in self.sets()]

    def core_config(self, name: str, target_width: int, target_height: int, max_zoom=None) -> dict:
        s = self.get(name)
        if s is None:
            raise KeyError(name)
        source = Path(s["source"])
        if not source.is_dir():
            raise ValueError(f"Source folder is missing: {source}")
        self._seed_state(name, source)
        state = self.state_dir(name)
        meta = _read_json(state / "focal_points.json").get("_meta") or {}
        tw = int(meta.get("target_width") or target_width)
        th = int(meta.get("target_height") or target_height)
        cfg = {
            "input_folder": str(source),
            "state_folder": str(state),
            "output_folder": str(self.output_dir(name)),
            "target_width": tw,
            "target_height": th,
            "export_mode": self.mode,
        }
        if max_zoom is not None:
            cfg["max_zoom"] = max_zoom
        return cfg

    # ---------- folder tools ----------

    def merge(self, names, dest_name: str, use_aligned: bool = True) -> dict:
        """Copy the chosen sets into a new in-workdir set ``dest_name``. Sources are never deleted.

        With ``use_aligned`` a set's exports are used when it has any, else its source media.
        """
        dest_name = (dest_name or "").strip()
        if not dest_name or "/" in dest_name or "\\" in dest_name or dest_name.startswith("."):
            raise ValueError("Give the merged set a plain folder name")
        dest = self.workdir / dest_name
        if dest.exists():
            raise ValueError(f"{dest_name} already exists in the working directory")
        folders, prefixes = [], []
        for name in names:
            s = self.get(name)
            if s is None:
                raise ValueError(f"No set named {name}")
            out = self.output_dir(name)
            folders.append(out if use_aligned and _contains_media(out) else Path(s["source"]))
            prefixes.append(name)
        return merge_folders(folders, dest, use_aligned=False, delete_sources=False, prefixes=prefixes)

    def fix_extensions(self, dry_run: bool = False) -> dict:
        """Fix image extensions in the in-workdir sets. External folders are only renamed
        in mode ``in_place`` (where changing the folders is the point).

        The set's focal data in ``.fpa/sets/<set>/`` follows the renamed files, and so do the
        tags in the folder's montage.json (``fix_media_extensions``).
        """
        folders = []
        for s in (self.sets() if self.in_place else self.internal_sets()):
            if not Path(s["source"]).is_dir():
                continue
            state = self.state_dir(s["name"])
            if not dry_run:
                try:  # tags still in the state folder (v0.5-v0.6) join the folder's first
                    montage_tags.move_sidecar(state, s["source"])
                except (montage_tags.SidecarError, OSError):
                    pass
            report = fix_media_extensions(s["source"], dry_run=dry_run)
            report["set"] = s["name"]
            renames = {r["from"]: r["to"] for r in report.get("renamed") or []}
            if renames and not dry_run:
                _rename_in_focal_json(state / "focal_points.json", renames)
            if report.get("renamed") or report.get("error"):
                folders.append(report)
        return {
            "root": str(self.workdir),
            "folders": folders,
            "renamed": sum(len(f.get("renamed") or []) for f in folders),
            "dry_run": bool(dry_run),
        }

