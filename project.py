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

import bisect
import errno
import io
import json
import logging
import os
import re
import shutil
import stat
import time
import uuid
import zipfile
import zlib
from datetime import datetime
from pathlib import Path

import file_versions
import in_place
import provenance
import tags as montage_tags
from aligner_core import JSON_VERSION, link_runs
from data_files import data_file_filter
from focal_merge import (
    WRITE_LOCK,
    find_path,
    folded,
    is_entry_key,
    match_names,
    merge_focal_data,
    read_when_free,
    replace_when_free,
    respell,
    same_name,
    same_path,
    spelled_as,
)
from batch import (
    MEDIA_EXTENSIONS,
    _contains_media,
    _has_export,
    _rename_in_focal_json,
    fix_media_extensions,
    focal_json_refusal,
    merge_folders,
)

logger = logging.getLogger(__name__)

PROJECT_FILE = "fpa_project.json"
STATE_DIR = ".fpa"
# Copied from a newly added folder. montage.json is not: tags stay in the media folder,
# where Montage reads them (the core edits that file).
STATE_FILES = ("focal_points.json",)
# Beside the working copy: the source's focal_points.json as last copied (to see later changes),
# and the flag left when the source changed entries this set also edited.
SEED_BASE = ".focal_points.source.json"
SEED_NOTE = ".focal_points.source-changed.json"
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
        data = json.loads(read_when_free(path).decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _parse_json(raw: bytes):
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_atomic(path: Path, raw: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    try:
        tmp.write_bytes(raw)
        replace_when_free(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def rename_when_free(src: Path, dest: Path) -> None:
    """``os.rename``, trying again for a few seconds: Windows refuses while Dropbox or a virus scanner still
    has a new file (or one inside a new folder) open."""
    for wait in (0.1, 0.2, 0.4, 0.8, 1.6):
        try:
            os.rename(src, dest)
            return
        except PermissionError:
            time.sleep(wait)
    os.rename(src, dest)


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


# A set too large for one share sheet comes from the phone as one zip cut into parts: X.zip.001, X.zip.002…
_ZIP_PART = re.compile(r"^(?P<whole>.+\.zip)\.(?P<n>\d{3})$", re.I)


def archive_first(path) -> Path:
    """The first part of a zip that comes in parts (whichever part is given); any other path as it is."""
    path = Path(path)
    m = _ZIP_PART.match(path.name)
    return path.with_name(f"{m['whole']}.001") if m else path


def archive_name(path) -> str:
    """``X.zip``, also for one in parts."""
    m = _ZIP_PART.match(Path(path).name)
    return m["whole"] if m else Path(path).name


def archive_files(path) -> list[Path]:
    """The files a zip is made of: itself, or its parts from .001 on, up to the first one missing."""
    path = archive_first(path)
    m = _ZIP_PART.match(path.name)
    if not m:
        return [path] if path.is_file() else []
    out = []
    while (part := path.with_name(f"{m['whole']}.{len(out) + 1:03d}")).is_file():
        out.append(part)
    return out


class _Joined(io.RawIOBase):
    """Files read as one, without a copy."""

    def __init__(self, paths):
        super().__init__()
        self._files, self._starts, self._size, self._at = [], [], 0, 0
        try:
            for p in paths:
                f = open(p, "rb")
                self._files.append(f)
                self._starts.append(self._size)
                self._size += os.fstat(f.fileno()).st_size
        except BaseException:
            self.close()
            raise

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self._at

    def seek(self, offset, whence=io.SEEK_SET):
        at = offset + {io.SEEK_SET: 0, io.SEEK_CUR: self._at, io.SEEK_END: self._size}[whence]
        if at < 0:
            raise OSError(errno.EINVAL, "Invalid argument")
        self._at = at
        return at

    def readinto(self, buffer):
        if self._at >= self._size:
            return 0
        i = bisect.bisect_right(self._starts, self._at) - 1
        f = self._files[i]
        f.seek(self._at - self._starts[i])
        n = f.readinto(buffer)
        self._at += n
        return n

    def close(self):
        for f in self._files:
            f.close()
        super().close()


class _PartsZip(zipfile.ZipFile):
    _joined = None

    def __init__(self, paths):
        self._joined = io.BufferedReader(_Joined(paths), 1 << 20)
        try:
            super().__init__(self._joined)
        except BaseException:
            self._joined.close()
            raise

    def close(self):
        super().close()
        if self._joined:
            self._joined.close()


def open_archive(path) -> zipfile.ZipFile:
    """A zip, whole or in parts. Parts still missing: BadZipFile, as the list of contents is in the last one."""
    path = archive_first(path)
    return _PartsZip(archive_files(path)) if _ZIP_PART.match(path.name) else zipfile.ZipFile(path)


def parts_problem(path) -> str:
    """What is wrong with a zip in parts that cannot be opened ("" when it can)."""
    label, n = archive_name(archive_first(path)), len(archive_files(path))
    try:
        open_archive(path).close()
    except zipfile.BadZipFile:
        return f"{label} is not complete: part {n + 1} is missing. Send it from the phone (again)"
    except OSError as e:
        return f"{label} cannot be read now ({e.strerror or e}). Try again in a moment"
    return ""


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
        data = self._read() or {}
        self.sources = self._sources_in(data)
        self.mode = data.get("mode") if data.get("mode") in MODES else "copy"
        # As last read or written: what changed on disk since came from another window or computer.
        self._disk = {"mode": self.mode, "sources": list(self.sources)}
        # set name -> sentence about a working copy refreshed from its source when it was opened
        self.refresh_notes: dict = {}

    # ---------- persistence ----------

    def _read(self):
        """fpa_project.json; {} when there is none, None when it is damaged. One that cannot be read now
        is an error (saving would write an empty list over it)."""
        try:
            raw = read_when_free(self.path)
        except FileNotFoundError:
            return {}
        except OSError as e:
            raise ValueError(f"{self.path} cannot be read now ({e}); try again") from e
        return _parse_json(raw)

    @staticmethod
    def _sources_in(data: dict) -> list:
        sources = data.get("sources")
        return [s for s in (sources if isinstance(sources, list) else [])
                if isinstance(s, dict) and s.get("name") and s.get("path")]

    def _take_in_changes(self):
        """Folders another window or computer added or removed since this one read the file."""
        if not self.path.exists():
            return
        data = self._read()
        if data is None:   # damaged: keep a copy, write what this window has
            backup = self.path.with_name(f"{PROJECT_FILE}.damaged-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
            shutil.copy2(self.path, backup)
            logger.warning(f"{self.path} is damaged; a copy was kept as {backup.name}")
            return
        theirs = self._sources_in(data)
        base = {s["path"] for s in self._disk["sources"]}
        mine, there = {s["path"] for s in self.sources}, {s["path"] for s in theirs}
        self.sources = [s for s in self.sources if s["path"] in there or s["path"] not in base]
        taken = {s["name"] for s in self.sources}
        for s in theirs:
            if s["path"] not in base and s["path"] not in mine:
                s = {**s, "name": self._unique_name(s["name"], taken)}
                taken.add(s["name"])
                self.sources.append(s)
        if self.mode == self._disk["mode"] and data.get("mode") in MODES:
            self.mode = data["mode"]

    def save(self):
        self._take_in_changes()
        data = {"version": 1, "mode": self.mode, "sources": self.sources}
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        replace_when_free(tmp, self.path)
        self._disk = {"mode": self.mode, "sources": list(self.sources)}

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
        out = self.internal_sets()
        names = {s["name"] for s in self.sources}
        clash = {folded(n) for n in names}
        # Windows can hold two folders whose names differ only in how "ü" is spelled: one that has data keeps it.
        spellings = [same_name(s["name"]) for s in out]
        twins = {s["name"] for s, n in zip(out, spellings)
                 if spellings.count(n) > 1 and self._state_is_of(s["name"], s["source"])}
        first = set()   # names an in-workdir folder keeps although an added one has them too
        for s in out:  # an in-workdir folder that appeared later must not take an added set's focal data
            if folded(s["name"]) in clash and self._state_is_of(s["name"], s["source"]):
                first.add(folded(s["name"]))   # up to 0.8.1 it did, and the data under the name is its own now
            elif s["name"] not in twins:
                s["name"] = self._unique_name(s["name"], names | twins)
            names.add(s["name"])
        for src in self.sources:
            name = src["name"]
            if folded(name) in first:
                name = self._unique_name(name, names)
                names.add(name)
            out.append({"name": name, "source": find_path(src["path"]), "external": True})
        return out

    def get(self, name: str):
        """The set of that name, spelled as here or as on the other computer (``s["name"]`` is as here)."""
        sets = self.sets()
        name = spelled_as(s["name"] for s in sets)(name)
        for s in sets:
            if s["name"] == name:
                return s
        return None

    def _unique_name(self, base: str, taken, free=lambda name: True) -> str:
        """``base``, else ``base-2``… Case is ignored: "Berlin" and "berlin" are one folder on disk."""
        taken = {folded(t) for t in taken}
        name, n = base, 2
        while folded(name) in taken or not free(name):
            name = f"{base}-{n}"
            n += 1
        return name

    def _state_is_of(self, name: str, folder: Path) -> bool:
        """Whether the focal data under ``name`` was last saved for ``folder``."""
        state = self.state_dir(name)
        made_for = provenance.resolve_stored(_read_json(state / "focal_points.json").get("_meta"), "source_folder", state)
        return made_for is not None and same_path(made_for.resolve(), Path(folder).resolve())

    def _state_fits(self, name: str, folder: Path) -> bool:
        """Whether focal data left under ``name`` can be ``folder``'s: it is unless it was made for
        another folder that is still there (then this is not that folder, moved)."""
        meta = _read_json(self.state_dir(name) / "focal_points.json").get("_meta")
        made_for = meta.get("source_folder") if isinstance(meta, dict) else None
        return not isinstance(made_for, str) or same_path(made_for, folder) or not Path(made_for).is_dir()

    def state_dir(self, name: str) -> Path:
        return find_path(self.workdir / STATE_DIR / "sets" / name)

    def output_dir(self, name: str) -> Path:
        found = find_path(self.workdir / f"{name}_aligned")
        other = found.name[:-len("_aligned")]
        if other != name:   # on Windows it can be the export of another set, whose name differs only in this
            here = os.listdir(self.workdir)
            if name in here and other in here:
                return self.workdir / f"{name}_aligned"
        return found

    def _inside_workdir(self, path: Path) -> bool:
        try:
            path.relative_to(respell(self.workdir, path))
            return True
        except ValueError:
            return False

    def add_sources(self, paths, expand: bool = False):
        """Reference folders from anywhere. Returns the list of added set names.

        A folder without loose media but with media subfolders adds each subfolder;
        ``expand`` does that even when the folder also has loose media.
        A folder that cannot be added does not keep the others out: ``self.skipped`` says why (an
        error only when nothing was added).
        """
        self.skipped = []
        taken = {s["name"] for s in self.sets()}
        known = [str(Path(s["path"]).resolve()) for s in self.sources]
        added = []
        for raw in paths:
            folder = Path(raw).expanduser().resolve()
            if not folder.is_dir():
                self.skipped.append(f"Not a folder: {folder}")
                continue
            if self._inside_workdir(folder):
                continue  # already listed as an in-workdir set
            if expand or not _contains_media(folder):
                folders = media_subfolders(folder)
                if not expand:
                    folders = [f for f in folders if f != folder]
            else:
                folders = [folder]
            if not folders:
                self.skipped.append(f"No photos or videos in {folder}")
                continue
            for f in folders:
                key = str(f)
                if any(same_path(key, k) for k in known):
                    continue
                name = self._unique_name(f.name, taken, lambda n: self._state_fits(n, f))
                taken.add(name)
                known.append(key)
                self.sources.append({
                    "name": name,
                    "path": key,
                    "added": datetime.now().isoformat(timespec="seconds"),
                })
                self._seed_state(name, f)
                added.append(name)
        if added:
            self.save()
        elif self.skipped:
            raise ValueError(". ".join(self.skipped))
        return added

    def remove_source(self, name: str) -> bool:
        """Forget an external folder. Its outputs and focal data stay in the working directory."""
        before = len(self.sources)
        name = spelled_as(s["name"] for s in self.sources)(name)
        self.sources = [s for s in self.sources if s["name"] != name]
        if len(self.sources) != before:
            self.save()
            return True
        return False

    # ---------- archives (phone app) ----------

    def _taken_names(self) -> set:
        """Names (``folded``) a new in-workdir set must not use: set names, anything in the
        workdir, sets with exports (``<name>_aligned*``) and leftover state dirs."""
        taken = {folded(s["name"]) for s in self.sets()}
        try:
            for p in self.workdir.iterdir():
                n = folded(p.name)
                taken.add(n)
                cut = n.find("_aligned")
                if cut > 0:
                    taken.add(n[:cut])
        except OSError:
            pass
        sets_root = self.workdir / STATE_DIR / "sets"
        try:
            taken |= {folded(p.name) for p in sets_root.iterdir()}
        except OSError:
            pass
        return taken

    def _free_set_name(self, base: str) -> str:
        """``base``, or ``base-2``, ``base-3``… when that name is taken (case ignored)."""
        taken = self._taken_names()
        name, n = base, 2
        while folded(name) in taken:
            name = f"{base}-{n}"
            n += 1
        return name

    def create_set(self, base: str, write) -> str | None:
        """Make a new in-workdir set. ``write(folder)`` puts the media into the folder it is given (a hidden
        temporary one, renamed when it is done, so a failure leaves nothing) and returns their names in the
        set's order. Returns the set's name (``base``, ``base-2``…), or None when nothing was written."""
        tmp = self.workdir / f"{ARCHIVE_TMP_PREFIX}{uuid.uuid4().hex[:12]}"
        tmp.mkdir()
        state = None
        try:
            order = write(tmp)
            if not order:
                shutil.rmtree(tmp, ignore_errors=True)
                return None
            name = self._free_set_name(_archive_set_name(base))
            dest, new_state = self.workdir / name, self.state_dir(name)
            meta = {"version": JSON_VERSION, **provenance.written_meta()}
            provenance.add_portable(meta, "source_folder", dest, new_state)
            new_state.parent.mkdir(parents=True, exist_ok=True)
            new_state.mkdir()
            state = new_state
            _write_atomic(state / "focal_points.json",
                          json.dumps({"_meta": meta, "order": list(order)}, indent=2).encode("utf-8"))
            rename_when_free(tmp, dest)
            return name
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            if state is not None:
                shutil.rmtree(state, ignore_errors=True)
            raise

    def import_archive(self, zip_path, report: dict | None = None, step=None) -> str:
        """Import a set sent from the phone app (a zip) as a new in-workdir set. Returns its name.

        A zip in parts (``X.zip.001``…) is read as one; any of its parts may be given.

        The archive holds one folder ``<Set name>/`` with the photos, focal_points.json and
        an optional montage.json (files at the root use the archive's name). Media and
        montage.json go to ``<workdir>/<name>/`` (``-2``, ``-3`` on a clash; the folder is
        written under a hidden temporary name first, so a failed import leaves nothing);
        focal_points.json becomes the set's state in ``.fpa/sets/<name>/``. ``report`` (when
        given) receives ``media``, ``runs``, ``skipped``, ``focal_points`` and ``tags``. A weave's
        runs come without files of their own: each becomes a link to its clip (``link_runs``).
        ``step(bytes)`` is called after each piece written; what it raises (Stop) ends the import.
        """
        path = archive_first(Path(zip_path).expanduser())
        label = archive_name(path)
        if not path.is_file():
            raise ValueError(f"Not a file: {path}")
        try:
            zf = open_archive(path)
        except (zipfile.BadZipFile, OSError) as e:
            if label != path.name:
                raise ValueError(parts_problem(path) or f"{label} cannot be read") from e
            raise ValueError(f"{label} is not a zip archive") from e
        with zf:
            base, members, skipped = _archive_members(zf, Path(label).stem, label)
            media = [m for m in members if m[1] not in ARCHIVE_STATE_FILES]
            if not media:
                raise ValueError(f"No photos or videos in {label}")
            need, free = sum(info.file_size for info, _ in members), shutil.disk_usage(self.workdir).free
            if need > free:     # also a small zip made to unpack without end
                raise ValueError(f"Not enough room for {label}: it needs {need / 1e9:.1f} GB, {free / 1e9:.1f} GB is free")
            name = self._free_set_name(_archive_set_name(base))
            dest = self.workdir / name
            state = self.state_dir(name)
            tmp = self.workdir / f"{ARCHIVE_TMP_PREFIX}{uuid.uuid4().hex[:12]}"
            tmp.mkdir()
            state_made = False
            renamed = {}
            runs = {"linked": [], "missing": []}
            try:
                for info, fname in members:
                    target = tmp / fname
                    n = 2
                    while target.exists():   # a Mac takes two spellings of "ü" for one name
                        target = tmp / f"{Path(fname).stem}_{n}{Path(fname).suffix}"
                        renamed[fname] = target.name
                        n += 1
                    with zf.open(info) as src, open(target, "xb") as out:
                        while chunk := src.read(1 << 20):
                            out.write(chunk)
                            if step:
                                step(len(chunk))
                    if info.date_time[0] > 1980:  # keep the file's date when the archive has one
                        stamp = datetime(*info.date_time).timestamp()
                        os.utime(target, (stamp, stamp))
                focal = tmp / "focal_points.json"
                _rename_in_focal_json(focal, renamed, tmp)
                data = {}
                if focal.exists():
                    data = _read_json(focal)
                    focal.unlink()  # lives in the state dir, not beside the media
                    if not data:
                        skipped.append("focal_points.json")
                sidecar = tmp / "montage.json"
                if sidecar.exists():
                    try:
                        montage_tags.rename_keys(tmp, renamed)
                        montage_tags.read_sidecar(tmp)
                    except montage_tags.SidecarError:
                        sidecar.unlink()  # an unusable sidecar would block every tag edit
                        skipped.append("montage.json")
                if dest.exists():
                    raise ValueError(f"{name} appeared in the working directory; try again")
                if data:
                    meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
                    meta.update(provenance.written_meta())
                    provenance.add_portable(meta, "source_folder", dest, state)
                    data["_meta"] = meta
                    state.parent.mkdir(parents=True, exist_ok=True)
                    state.mkdir()  # free: the name is not taken by a state dir
                    state_made = True
                    tmp_json = state / ".focal_points.json.import"
                    tmp_json.write_text(json.dumps(data, indent=2), encoding="utf-8")
                    os.replace(tmp_json, state / "focal_points.json")
                rename_when_free(tmp, dest)
                if state_made:
                    try:
                        runs = link_runs(dest, state / "media", data)
                    except OSError as e:     # tried again when the set is opened
                        logger.warning(f"{name}: runs not linked: {e}")
                    skipped += runs["missing"]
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
                "runs": len(runs["linked"]),
                "skipped": skipped,
                "focal_points": bool(data),
                "tags": (dest / "montage.json").is_file(),
            })
        return name

    def _seed_state(self, name: str, source: Path, resolve: bool = False):
        """Copy existing focal data from the source, so earlier work carries over, and keep the copy
        in step when the source's file changes later (DepthSeg re-ran, the phone sent a new set).

        Beside the working copy, ``SEED_BASE`` holds the source file as last copied. When the
        source differs from it, the change is merged into the working copy (``merge_focal_data``,
        top-level keys three-way): what this set did not edit takes the source's version. When the
        set edited an entry the source also changed, refreshing would lose an edit: the set is
        flagged (``SEED_NOTE``, ``source_changed`` in the set list) and nothing is written, until
        ``resolve`` (opening the set): then the set's edits win for those entries and the note for
        the status line is kept in ``refresh_notes[name]``."""
        state = self.state_dir(name)
        for fname in STATE_FILES:
            src = source / fname
            dst = state / fname
            if not src.is_file():
                continue
            if not dst.exists():
                state.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                try:
                    shutil.copy2(src, state / SEED_BASE)
                except OSError:
                    pass
            elif fname == "focal_points.json":
                try:
                    with WRITE_LOCK:
                        self._refresh_from_source(name, state, src, dst, resolve)
                except OSError as e:  # never block listing / opening a set
                    logger.warning(f"Could not refresh {dst} from {src}: {e}")

    def _refresh_from_source(self, name: str, state: Path, src: Path, dst: Path, resolve: bool):
        base_path = state / SEED_BASE
        note_path = state / SEED_NOTE
        if montage_tags.is_online_only(src):
            return  # reading would download it; check again once it is on disk
        src_bytes = src.read_bytes()
        if base_path.is_file():
            base_bytes = base_path.read_bytes()
            if base_bytes == src_bytes:
                return  # the source has not changed since it was copied
            base = _parse_json(base_bytes)
        else:
            # Copied before 0.6.2, without a record of what was copied.
            dst_bytes = dst.read_bytes()
            if dst_bytes == src_bytes or src.stat().st_mtime <= dst.stat().st_mtime:
                _write_atomic(base_path, src_bytes)  # the copy is the newer work: start from here
                return
            base = None
        theirs = _parse_json(src_bytes)
        if theirs is None:
            return  # unreadable (half written?): try again later
        # Locked: an OSError, so nothing is written. Taken as empty, the set's edits would be dropped.
        ours = _parse_json(read_when_free(dst)) or {}
        for which, data in (("source", theirs), ("working copy", ours)):
            status, text = file_versions.check("fpa.focal", data)
            if status == file_versions.UNKNOWN:
                # Another major version: merging would write over (or into) a file this app
                # does not know. The set keeps its working copy as it is.
                logger.warning(f"{name}: {which} {text}; not refreshed")
                return
        names = [f.name for f in _media_files(src.parent)]
        base, ours, theirs = (match_names(d, names) for d in (base, ours, theirs))
        if base is None:
            # Unknown starting point: the set's own keys stay, entries that differ are conflicts.
            base = {k: v for k, v in theirs.items() if not is_entry_key(k)}
        merged, report = merge_focal_data(base, ours, theirs, top="merge")
        conflicts = report["conflicts"]
        if conflicts and not resolve:
            note = {"source": str(src), "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "conflicts": conflicts}
            if _read_json(note_path).get("conflicts") != conflicts:
                _write_atomic(note_path, json.dumps(note, indent=1).encode("utf-8"))
            return
        _write_atomic(dst, json.dumps(merged, indent=2).encode("utf-8"))
        _write_atomic(base_path, src_bytes)
        try:
            note_path.unlink()
        except FileNotFoundError:
            pass
        taken = [k for k in report["taken"] if is_entry_key(k)]
        parts = []
        if taken:
            parts.append(f"took its changes for {len(taken)} picture{'s' if len(taken) != 1 else ''}")
        edited = [k for k in conflicts if is_entry_key(k)]
        if edited:
            shown = ", ".join(edited[:3]) + (f" and {len(edited) - 3} more" if len(edited) > 3 else "")
            parts.append(f"kept your edits for {shown}")
        if parts:
            self.refresh_notes[name] = (
                f"The source folder's focal_points.json changed since it was copied: {'; '.join(parts)}.")
        logger.info(f"Refreshed {dst} from {src}: {report}")

    def source_changed(self, name: str):
        """The flag ``_seed_state`` left for a set (``{source, at, conflicts}``), or None."""
        note = _read_json(self.state_dir(name) / SEED_NOTE)
        return note if note.get("conflicts") else None

    # ---------- status ----------

    def set_info(self, s: dict) -> dict:
        name = s["name"]
        source = Path(s["source"])
        self._seed_state(name, source)
        state = self.state_dir(name)
        data = _read_json(state / "focal_points.json")
        media = {f.name for f in _media_files(source)}
        media |= {f.name for f in _media_files(state / "media")}
        if not media:   # a stopped Work in place run still has them: the set can be opened, which ends it
            media = {f.name for f in _media_files(source / in_place.STAGING)}
        data = match_names(data, media)
        discarded = set(data.get("discarded") or [])
        media -= discarded
        focal = sum(
            1 for k, v in data.items()
            if k in media and isinstance(v, dict) and "focal_x" in v
        )
        output = self.output_dir(name)
        meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
        in_place_done = bool(meta.get("in_place_exported"))
        exported = in_place_done if self.in_place else (_has_export(output) or in_place_done)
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
            "source_changed": self.source_changed(name),
        }

    def list_sets(self):
        return [self.set_info(s) for s in self.sets()]

    def core_config(self, name: str, target_width: int, target_height: int, max_zoom=None) -> dict:
        s = self.get(name)
        if s is None:
            raise KeyError(name)
        name, source = s["name"], Path(s["source"])
        if not source.is_dir():
            raise ValueError(f"Source folder is missing: {source}")
        self._seed_state(name, source, resolve=True)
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

        With ``use_aligned`` a set's exports are used when it has them all, else its source media. What only
        the app has of a set (runs, duplicates, stills in ``.fpa/sets/<set>/media``) and is not in those is not
        merged; the first of ``warnings`` says how many and which.
        """
        dest_name = (dest_name or "").strip()
        if not dest_name or "/" in dest_name or "\\" in dest_name or dest_name.startswith("."):
            raise ValueError("Give the merged set a plain folder name")
        dest = self.workdir / dest_name
        if dest.exists():
            raise ValueError(f"{dest_name} already exists in the working directory")
        folders, prefixes, left_out = [], [], {}
        for name in names:
            s = self.get(name)
            if s is None:
                raise ValueError(f"No set named {name}")
            out = self.output_dir(name)
            whole = use_aligned and _has_export(out)
            folders.append(out if whole else Path(s["source"]))
            prefixes.append(s["name"])
            only_here = [] if in_place.unfinished(folders[-1]) else self._only_in_app(s["name"], out if whole else None)
            if only_here:
                left_out[s["name"]] = only_here
        report = merge_folders(folders, dest, use_aligned=False, delete_sources=False, prefixes=prefixes)
        if left_out:
            n = sum(map(len, left_out.values()))
            which = "; ".join(
                f"{name} ({len(files)}): {', '.join(files[:5])}" + (f" and {len(files) - 5} more" if len(files) > 5 else "")
                for name, files in left_out.items())
            report["warnings"].insert(0, (
                f"{n} file{'s' if n != 1 else ''} made in the app (runs, duplicates, stills) "
                f"{'are' if n != 1 else 'is'} not in the merged set. {which}"))
        return report

    def _only_in_app(self, name: str, export=None) -> list:
        """The names in a set's list whose files are in its state folder only, not in its source; with ``export``
        (its export folder) those that are not in there either: made since, or without a focal point."""
        state = self.state_dir(name)
        names = sorted(f.name for f in _media_files(state / "media"))
        data = match_names(_read_json(state / "focal_points.json"), names)
        discarded = set(data.get("discarded") or [])
        if export is not None:
            try:
                files = _read_json(export / "fpa_export.json")["files"]
                discarded |= set(map(spelled_as(names), [f["source"] for f in files]))
            except (KeyError, TypeError):   # no record (an old export): nothing to tell by
                return []
        return [n for n in names if n not in discarded]

    def fix_extensions(self, dry_run: bool = False) -> dict:
        """Fix image extensions in the in-workdir sets. External folders are only renamed
        in mode ``in_place`` (where changing the folders is the point).

        The set's focal data in ``.fpa/sets/<set>/`` follows the renamed files, and so do the
        tags in the folder's montage.json (``fix_media_extensions``).
        """
        folders = []
        for s in self.sets():
            if s["external"] and not self.in_place:
                continue
            if not Path(s["source"]).is_dir():
                continue
            state = self.state_dir(s["name"])
            if not dry_run:
                try:  # tags still in the state folder (v0.5-v0.6) join the folder's first
                    montage_tags.move_sidecar(state, s["source"])
                except (montage_tags.SidecarError, OSError):
                    pass
            refusal = focal_json_refusal(state / "focal_points.json")
            if refusal:
                folders.append({"folder": s["source"], "set": s["name"], "renamed": [],
                                "error": f"{refusal}; nothing renamed", "dry_run": bool(dry_run)})
                continue
            report = fix_media_extensions(s["source"], dry_run=dry_run)
            report["set"] = s["name"]
            renames = {r["from"]: r["to"] for r in report.get("renamed") or []}
            if renames and not dry_run:
                _rename_in_focal_json(state / "focal_points.json", renames, s["source"])
            if report.get("renamed") or report.get("error"):
                folders.append(report)
        return {
            "root": str(self.workdir),
            "folders": folders,
            "renamed": sum(len(f.get("renamed") or []) for f in folders),
            "dry_run": bool(dry_run),
        }

