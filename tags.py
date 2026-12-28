"""Montage tags: read and edit the ``montage.json`` sidecar beside the media.

Montage (the TouchDesigner player in ``~/Dev/montage``) builds its media library from
one ``montage.json`` per media folder. Its scanner and CLI tagger are
``bridge/library.py`` there; this module writes the same file so tags added while
aligning reach Montage (and from there Resolve).

Sidecar format (``library.py`` compatible)::

    {"_meta": {"format": "montage.sidecar", "version": 0},
     "tags": ["folder-level tags"],
     "assets": {"<filename>": {"tags": ["lowercase", "sorted"], ...other keys...}}}

Rules kept here:
- tags are lowercase, stored sorted and unique; an asset entry left empty is removed;
- every other key (asset ``sound`` / ``relations`` / ``thread`` / ``note`` / ``resolve``,
  top-level keys) is preserved untouched;
- writes are atomic (temp file in the same folder, then ``os.replace``), ``sort_keys``, and stamp
  ``_meta.written_by`` / ``_meta.written_at``;
- ``tags`` (folder or asset) may be one text instead of a list: read as one tag, as Montage's
  ``library._tag_list`` does, and written back as a list;
- the format version is checked before every write (``file_versions``): a newer minor version
  is written keeping what this app does not know, another major version or format is never
  written over (``SidecarError``, so the UI shows the tags read-only);
- a sidecar that exists but cannot be read or parsed is never replaced (that would wipe
  its tags), and a Dropbox online-only file (macOS ``SF_DATALESS``, Windows
  ``FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS``) is never read (reading downloads it): both raise
  ``SidecarError``.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import threading
from collections import Counter
from pathlib import Path
from typing import Iterable, Optional

import file_versions
import montage_home
import provenance
from focal_merge import replace_when_free, same_name

logger = logging.getLogger(__name__)

SIDECAR = "montage.json"
SIDECAR_META = {"format": "montage.sidecar", "version": 0}
SF_DATALESS = 0x40000000  # macOS st_flags: content not on disk (cloud placeholder)
# Windows st_file_attributes: a cloud placeholder (Dropbox online-only); reading downloads it.
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000

# Montage's library index, used only to suggest tags. Env beats the pref, the pref beats
# the default; an empty value turns the library vocabulary off.
LIBRARY_INDEX_ENV = "FPA_MONTAGE_INDEX"
LIBRARY_INDEX_PREF = "montage_index"
# Derived index tags that are not worth suggesting (``kind:image`` etc. contain ':').
LIBRARY_SKIP = {"offline", "discarded"}

# Resolve sync state belongs to one clip in Resolve's media pool; a duplicate is not in it.
RESOLVE_KEYS = ("resolve", "resolve_sent", "resolve_stale")

# Montage's query language splits on whitespace and ( ) & | !; Resolve keywords split on , ;
_SEPARATORS = re.compile(r"[,;]")
_FORBIDDEN = re.compile(r"[()&|!]")

_lock = threading.RLock()
_library_cache: dict = {}


class SidecarError(Exception):
    """montage.json exists but cannot be used: online-only in Dropbox, unreadable or damaged."""


def sidecar_path(folder) -> Path:
    return Path(folder) / SIDECAR


def is_online_only(path, st: Optional[os.stat_result] = None) -> bool:
    """True for a Dropbox online-only placeholder (reading it would download it)."""
    try:
        st = st or os.stat(path)
    except OSError:
        return False
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS
                or getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS)


def read_sidecar(folder) -> dict:
    """The folder's sidecar ({} when there is none). Raises SidecarError when it exists but
    cannot be used, so no writer ever replaces it with a fresh one."""
    path = sidecar_path(folder)
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return {}
    except OSError as err:
        raise SidecarError(f"{path}: {err}") from err
    if is_online_only(path, st):
        raise SidecarError(f"{path} is online-only in Dropbox (make it available offline first)")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as err:
        raise SidecarError(f"{path}: {err}") from err
    if not isinstance(data, dict):
        raise SidecarError(f"{path}: not a JSON object")
    if not isinstance(data.get("assets", {}), dict):
        raise SidecarError(f"{path}: 'assets' is not an object")
    if not isinstance(data.get("tags", []), (list, str)):
        raise SidecarError(f"{path}: 'tags' is not a list")
    return data


def write_refusal(data) -> Optional[str]:
    """Why this app must not write over a sidecar with this content (another major version or
    format), or None."""
    status, text = file_versions.check("montage.sidecar", data)
    return text if status == file_versions.UNKNOWN else None


def _clean_tag(raw: str) -> str:
    """Montage's ``library.clean_tag``: lowercase, runs of whitespace as '_'."""
    return re.sub(r"\s+", "_", str(raw).strip().lower())


def _tag_list(value) -> list:
    """A sidecar's ``tags``: a list, or one text (one tag, not its letters; Montage's ``_tag_list``)."""
    if isinstance(value, str):
        return [_clean_tag(value)] if value.strip() else []
    return list(value) if isinstance(value, list) else []


def _tags_as_lists(data: dict) -> dict:
    """``data`` with every one-text ``tags`` (folder and assets) as a list (the contract's form)."""
    out = dict(data)
    if isinstance(out.get("tags"), str):
        out["tags"] = _tag_list(out["tags"])
    assets = out.get("assets")
    if isinstance(assets, dict) and any(isinstance(e, dict) and isinstance(e.get("tags"), str)
                                        for e in assets.values()):
        out["assets"] = {n: ({**e, "tags": _tag_list(e["tags"])}
                             if isinstance(e, dict) and isinstance(e.get("tags"), str) else e)
                         for n, e in assets.items()}
    return out


def write_sidecar(folder, data: dict, tmp_name: Optional[str] = None) -> None:
    """Write the whole sidecar or nothing (temp file beside it, then a rename), like
    ``library.write_json_atomic(path, data, sort_keys=True)``. ``_meta`` gets ``written_by`` /
    ``written_at`` (this app and now); every other key, also another tool's ``_written_by``, stays."""
    path = sidecar_path(folder)
    refusal = write_refusal(data)
    if refusal:
        raise SidecarError(f"{path}: {refusal}")
    status, text = file_versions.check("montage.sidecar", data)
    if status == file_versions.NEWER:
        logger.warning("%s: %s", path, text)
    meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else dict(SIDECAR_META)
    data = {**_tags_as_lists(data), "_meta": {**meta, **provenance.written_meta()}}
    tmp = path.parent / (tmp_name or f".{SIDECAR}.tmp{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(json.dumps(data, indent=1, sort_keys=True))
        replace_when_free(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


# ---------------------------------------------------------------- tag values

def normalize_tag(raw) -> str:
    """Lowercase, trimmed, inner whitespace as '_' (Montage's queries split on spaces).
    Raises ValueError for an empty tag or one with Montage query characters."""
    tag = re.sub(r"\s+", "_", str(raw).strip().lower())
    if not tag:
        raise ValueError("Empty tag")
    if _FORBIDDEN.search(tag):
        raise ValueError(f"Tag {raw!r} cannot contain ( ) & | !")
    return tag


def parse_tags(values: Iterable) -> set:
    """Normalized tags from a list of strings; each may hold several, split on ',' or ';'."""
    out = set()
    for value in values or []:
        for part in _SEPARATORS.split(str(value)):
            if part.strip():
                out.add(normalize_tag(part))
    return out


class _Entries:
    """A sidecar's ``assets`` by the names of files on this disk. The other computer may have written "Küche.jpg"
    with the other spelling of "ü" (``same_name``): that entry is the file's too, unless the folder has a file of
    that very name or it is one of ``names`` (files that were just renamed or removed). ``new``: names the folder
    has only since then; an entry under one of them is still the renamed file's."""

    def __init__(self, assets: dict, folder, names: Iterable[str] = (), new: Iterable[str] = ()):
        self.assets, self.folder, self.others, self.new = assets, folder, set(names), set(new)
        self._listed = False
        self._keys: dict = {}
        for k in assets:
            self._keys.setdefault(same_name(k), []).append(k)

    def _is_another_file(self, key) -> bool:
        if not self._listed:
            self._listed = True
            try:
                self.others.update(set(os.listdir(self.folder)) - self.new)
            except OSError:
                pass
        return key in self.others

    def keys(self, name) -> list:
        """The keys of the file's entries (two when both computers wrote one), its own spelling first."""
        same = [k for k in self._keys.get(same_name(name), ()) if k != name and k in self.assets]
        return [name] * (name in self.assets) + [k for k in same if not self._is_another_file(k)]

    def get(self, name):
        """The file's entry, two of them joined; None when it has none."""
        entry = None
        for k in reversed(self.keys(name)):
            entry = self.assets[k] if entry is None else _merge_entry(entry, self.assets[k])
        return entry

    def pop(self, name):
        entry = self.get(name)
        for k in self.keys(name):
            del self.assets[k]
        return entry

    def put(self, name, entry) -> None:
        """The one entry of the file from now on, under the key that is there (the other computer finds it by
        that), else its name on this disk, by which Montage here finds it."""
        key = [*self.keys(name), name][0]
        self.pop(name)
        self.assets[key] = entry
        if key not in self._keys.setdefault(same_name(key), []):
            self._keys[same_name(key)].append(key)


def _entry_tags(entry) -> list:
    if not isinstance(entry, dict):
        return []
    tags = entry.get("tags")
    if isinstance(tags, str):
        return _tag_list(tags)
    if not isinstance(tags, list):
        return []
    return sorted({str(t).lower() for t in tags if isinstance(t, str) and t.strip()})


# ---------------------------------------------------------------- read / edit

def folder_tags(folder, filenames: Iterable[str]) -> dict:
    """``{available, error, folder_tags, files: {name: [tags]}}`` for the session's files.

    An unusable sidecar gives ``available: False`` with the reason, never an exception."""
    names = list(filenames)
    try:
        sc = read_sidecar(folder)
    except SidecarError as err:
        return {"available": False, "error": str(err), "folder_tags": [], "files": {n: [] for n in names}}
    assets = _Entries(sc.get("assets") or {}, folder, names)
    refusal = write_refusal(sc) if sc else None
    return {
        # Another major version: its tags are shown, but not editable here.
        "available": refusal is None,
        "error": f"{refusal} (tags are read-only here)" if refusal else None,
        "folder_tags": sorted({str(t).lower() for t in _tag_list(sc.get("tags")) if isinstance(t, str)}),
        "files": {n: _entry_tags(assets.get(n)) for n in names},
    }


def edit_tags(folder, filenames: Iterable[str], add: Iterable = (), remove: Iterable = ()) -> dict:
    """Add then remove tags on each file's sidecar entry; returns ``{name: [tags]}``.

    All or nothing: a bad tag (ValueError) or an unusable sidecar (SidecarError) raises
    before anything is written. The file is written only when a tag set changed."""
    names = list(dict.fromkeys(filenames))
    add_set = parse_tags(add)
    remove_set = set()
    for value in remove or []:
        for part in _SEPARATORS.split(str(value)):
            if part.strip():
                # Also match a legacy tag stored with spaces.
                remove_set.add(part.strip().lower())
                remove_set.add(re.sub(r"\s+", "_", part.strip().lower()))
    for n in names:
        if not n or "/" in n or "\\" in n or n in (".", ".."):
            raise ValueError(f"Not a plain filename: {n!r}")
    with _lock:
        sc = read_sidecar(folder)
        assets = sc.get("assets")
        if assets is None:
            assets = {}
        entries = _Entries(assets, folder, names)
        result = {}
        changed = False
        for n in names:
            keys = entries.keys(n)
            entry = entries.get(n) if keys else {}
            if not all(isinstance(assets[k], dict) for k in keys):
                raise SidecarError(f"{sidecar_path(folder)}: entry for {n!r} is not an object")
            before = set(_entry_tags(entry))
            after = (before | add_set) - remove_set
            if after != before:
                entry = dict(entry)
                if after:
                    entry["tags"] = sorted(after)
                else:
                    entry.pop("tags", None)
                if entry:
                    entries.put(n, entry)
                else:
                    entries.pop(n)
                changed = True
            result[n] = sorted(after)
        if changed:
            sc.setdefault("_meta", dict(SIDECAR_META))
            sc["assets"] = assets
            write_sidecar(folder, sc)
    return result


def folders_tags(groups: dict) -> dict:
    """``folder_tags`` over several folders (``{folder: [names]}``; the first one is the media
    folder, whose folder tags are shown). Files kept elsewhere (the Aligner's duplicates and
    split parts) have their own sidecar beside them. Unavailable when any sidecar is."""
    items = list(groups.items())
    if not items:
        return {"available": True, "error": None, "folder_tags": [], "files": {}}
    info = folder_tags(*items[0])
    for folder, names in items[1:]:
        more = folder_tags(folder, names)
        info["files"].update(more["files"])
        if not more["available"] and info["available"]:
            info["available"], info["error"] = False, more["error"]
    return info


def edit_tags_in(groups: dict, add: Iterable = (), remove: Iterable = ()) -> dict:
    """``edit_tags`` over several folders (``{folder: [names]}``). All or nothing: every
    sidecar is checked and the tags parsed before the first one is written."""
    parse_tags(add)
    with _lock:
        for folder in groups:
            check_sidecar(folder)
        out = {}
        for folder, names in groups.items():
            out.update(edit_tags(folder, names, add, remove))
        return out


def check_sidecar(folder) -> None:
    """Raise SidecarError when the folder has a sidecar that cannot be read, or one this app must
    not write over (another major version). Callers about to rename files check this first, so
    tags are never left on the old names."""
    refusal = write_refusal(read_sidecar(folder) or {})
    if refusal:
        raise SidecarError(f"{sidecar_path(folder)}: {refusal}")


def rename_keys(folder, renames: dict, tmp_name: Optional[str] = None) -> bool:
    """Move sidecar entries with renamed files (``{old: new}``). When the new name already
    has an entry the two merge (tags united). Returns True when the file changed."""
    if not renames or not sidecar_path(folder).exists():
        return False
    with _lock:
        sc = read_sidecar(folder)
        assets = sc.get("assets")
        if not assets:
            return False
        # All out first: a new name can be another file's old one (0000_a.jpg <-> 0001_a.jpg).
        entries = _Entries(assets, folder, renames, (n.removeprefix(PARKED) for n in renames.values()))
        moved = {old: entries.pop(old) for old, new in renames.items() if old != new and entries.keys(old)}
        changed = bool(moved)
        entries = _Entries(assets, folder)
        for old, entry in moved.items():
            entries.put(renames[old], _merge_entry(entries.get(renames[old]), entry))
        if changed:
            write_sidecar(folder, sc, tmp_name)
        return changed


# Entries of files Work in place is renaming, until focal_points.json has the new names: a run stopped in
# between can tell a name of before from one of after (0001_a.jpg can be both).
PARKED = ".fpa_in_place/"
_PARK_TMP = f".{SIDECAR}.in_place"   # one name: what a stopped run left half written is written again


def park_keys(folder, own_folder, own: Iterable[str], renames: dict) -> None:
    """First half of a rename that can be stopped and run again: ``own`` entries come over from
    ``own_folder``, then all of ``renames`` wait under ``PARKED`` + their new name. Nothing when they do."""
    if any(k.startswith(PARKED) for k in read_sidecar(folder).get("assets") or {}):
        return
    move_keys(own_folder, folder, own, _PARK_TMP)
    rename_keys(folder, {old: PARKED + new for old, new in renames.items() if old != new}, _PARK_TMP)


def unpark_keys(folder) -> None:
    """Second half: the waiting entries get their new names (merged with one that is there)."""
    rename_keys(folder, {k: k[len(PARKED):] for k in read_sidecar(folder).get("assets") or {}
                         if k.startswith(PARKED)}, _PARK_TMP)


def copy_key(folder, src: str, dst: str, dst_folder=None) -> bool:
    """Give a duplicated file its source's sidecar entry (tags, sound, relations...), without
    the Resolve sync state. ``dst_folder`` (default ``folder``) is where the copy lives: its
    entry goes into that folder's sidecar. Returns True when a file changed."""
    dst_folder = Path(dst_folder) if dst_folder is not None else Path(folder)
    if not sidecar_path(folder).exists():
        return False
    with _lock:
        sc = read_sidecar(folder)
        entry = _Entries(sc.get("assets") or {}, folder).get(src)
        if not isinstance(entry, dict):
            return False
        new = {k: copy.deepcopy(v) for k, v in entry.items() if k not in RESOLVE_KEYS}
        if not new:
            return False
        same = sidecar_path(dst_folder).resolve() == sidecar_path(folder).resolve()
        out = sc if same else (read_sidecar(dst_folder) if sidecar_path(dst_folder).exists() else {})
        assets = out.get("assets") or {}
        if assets.get(dst) == new:
            return False
        _Entries(assets, dst_folder).put(dst, new)
        out.setdefault("_meta", dict(SIDECAR_META))
        out["assets"] = assets
        write_sidecar(dst_folder, out)
        return True


def thread_name(stem) -> str:
    """A thread named after a clip: its stem as a tag (lower case, spaces as '_', without the
    query characters ( ) & | !). Montage shows it as the tag ``thread:<name>``."""
    name = _FORBIDDEN.sub("", re.sub(r"\s+", "_", str(stem).strip().lower())).strip("_")
    return name or "clip"


def add_stills(src_folder, src: str, dst_folder, names: Iterable[str], thread: str) -> bool:
    """Give stills taken from clip ``src`` the clip's sidecar entry (as ``copy_key``, without the
    Resolve sync state) and a ``thread`` key: the clip's own thread when it has one, else
    ``thread``. One write into ``dst_folder``'s sidecar. Returns True when it was written."""
    names = list(names)
    if not names:
        return False
    with _lock:
        src_sc = read_sidecar(src_folder)
        entry = _Entries(src_sc.get("assets") or {}, src_folder).get(src)
        base = {k: copy.deepcopy(v) for k, v in entry.items() if k not in RESOLVE_KEYS} \
            if isinstance(entry, dict) else {}
        if not base.get("thread"):
            base["thread"] = thread
        same = sidecar_path(dst_folder).resolve() == sidecar_path(src_folder).resolve()
        out = src_sc if same else read_sidecar(dst_folder)
        assets = out.get("assets") or {}
        entries = _Entries(assets, dst_folder)
        for name in names:
            entries.put(name, copy.deepcopy(base))
        out.setdefault("_meta", dict(SIDECAR_META))
        out.setdefault("tags", [])
        out["assets"] = assets
        write_sidecar(dst_folder, out)
        return True


def drop_keys(folder, names: Iterable[str]) -> bool:
    """Remove the sidecar entries of files this app removed (stills taken back by Undo)."""
    names = set(names)
    if not names or not sidecar_path(folder).exists():
        return False
    with _lock:
        sc = read_sidecar(folder)
        assets = sc.get("assets") or {}
        entries = _Entries(assets, folder, names)
        gone = [n for n in names if entries.keys(n)]
        if not gone:
            return False
        for n in gone:
            entries.pop(n)
        write_sidecar(folder, sc)
        return True


def _merge_entry(existing, moved):
    """``moved`` over ``existing``, tags united (a rename or move onto a name with an entry)."""
    if isinstance(existing, dict) and isinstance(moved, dict):
        merged = {**existing, **moved}
        tags = set(_entry_tags(existing)) | set(_entry_tags(moved))
        if tags:
            merged["tags"] = sorted(tags)
        return merged
    return moved


def move_keys(src_folder, dst_folder, names: Iterable[str], tmp_name: Optional[str] = None) -> list:
    """Move the entries of ``names`` from ``src_folder``'s sidecar into ``dst_folder``'s (the
    files moved, or their entries were written to the wrong folder). An entry already in the
    destination merges (tags united). The source file is removed when nothing is left in it.
    Returns the names moved. Raises SidecarError when either file cannot be read (nothing is
    changed then)."""
    names = list(dict.fromkeys(names))
    if not names or not sidecar_path(src_folder).exists():
        return []
    if sidecar_path(src_folder).resolve() == sidecar_path(dst_folder).resolve():
        return []
    with _lock:
        src = read_sidecar(src_folder)
        src_assets = src.get("assets") or {}
        entries = _Entries(src_assets, src_folder, names)
        moving = [n for n in names if entries.keys(n)]
        if not moving:
            return []
        dst = read_sidecar(dst_folder) if sidecar_path(dst_folder).exists() else {}
        dst.setdefault("_meta", dict(SIDECAR_META))
        dst_assets = dst.get("assets") or {}
        there = _Entries(dst_assets, dst_folder, names)
        for n in moving:
            there.put(n, _merge_entry(there.get(n), entries.pop(n)))
        dst["assets"] = dst_assets
        write_sidecar(dst_folder, dst, tmp_name)
        src["assets"] = src_assets
        rest = {k: v for k, v in src.items() if k not in ("_meta", "assets")}
        if not src_assets and not rest:
            sidecar_path(src_folder).unlink()
        else:
            write_sidecar(src_folder, src, tmp_name)
        return moving


def move_sidecar(src_folder, dst_folder) -> str:
    """Bring a sidecar written in ``src_folder`` into ``dst_folder``'s (the media folder, where
    Montage reads it). Tags are united per file and for the folder; other keys keep the
    destination's value and gain the ones it lacks. The source file is then removed (when it
    held no tags) or kept as ``montage.json.merged``. Returns "none", "removed" or "merged".
    Raises SidecarError when either file cannot be read (nothing is changed then)."""
    src = sidecar_path(src_folder)
    if not src.exists():
        return "none"
    with _lock:
        old = read_sidecar(src_folder)
        dst = read_sidecar(dst_folder) if sidecar_path(dst_folder).exists() else {}
        old_assets = {k: v for k, v in (old.get("assets") or {}).items() if isinstance(v, dict) and v}
        if not old_assets and not old.get("tags"):
            src.unlink()
            return "removed"
        out = copy.deepcopy(dst) or {"_meta": {"format": "montage.sidecar", "version": 0}}
        for k, v in old.items():
            if k not in ("assets", "tags") and k not in out:
                out[k] = copy.deepcopy(v)
        folder = sorted(set(_entry_tags(out)) | set(_entry_tags(old)))
        if folder:
            out["tags"] = folder
        assets = out.setdefault("assets", {})
        entries = _Entries(assets, dst_folder)
        for name, entry in old_assets.items():
            have = entries.get(name)
            if not isinstance(have, dict):
                entries.put(name, copy.deepcopy(entry))
                continue
            merged = {**copy.deepcopy(entry), **have}
            tags = sorted(set(_entry_tags(have)) | set(_entry_tags(entry)))
            if tags:
                merged["tags"] = tags
            entries.put(name, merged)
        write_sidecar(dst_folder, out)
        src.replace(src.with_name(SIDECAR + ".merged"))
        return "merged"


# ---------------------------------------------------------------- vocabulary

def library_index_path(prefs: Optional[dict] = None) -> Optional[Path]:
    """Montage's library index: $FPA_MONTAGE_INDEX, else the ``montage_index`` pref, else
    where Montage says it is (``montage_home.index_path``: its ``bridge/paths.py``, else
    ``~/Library/Caches/Montage/library/index.json``). None when set to an empty value."""
    if LIBRARY_INDEX_ENV in os.environ:
        value = os.environ[LIBRARY_INDEX_ENV].strip()
    elif prefs and LIBRARY_INDEX_PREF in prefs:
        value = str(prefs.get(LIBRARY_INDEX_PREF) or "").strip()
    else:
        return montage_home.index_path(prefs)
    return Path(value).expanduser() if value else None


def library_vocabulary(path) -> Counter:
    """Tag -> asset count from Montage's index.json (``assets[].tags``), without derived
    ``field:value`` tags, ``offline`` and ``discarded``. Empty when the index is missing,
    online-only or unreadable; cached per file mtime/size."""
    if not path:
        return Counter()
    path = Path(path)
    try:
        st = os.stat(path)
    except OSError:
        return Counter()
    if is_online_only(path, st):
        return Counter()
    key = (str(path), st.st_mtime_ns, st.st_size)
    cached = _library_cache.get(str(path))
    if cached and cached[0] == key:
        return cached[1]
    counts: Counter = Counter()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        assets = data.get("assets") if isinstance(data, dict) else None
        if isinstance(assets, dict):
            assets = list(assets.values())
        for a in assets or []:
            if not isinstance(a, dict):
                continue
            for t in a.get("tags") or []:
                if not isinstance(t, str):
                    continue
                t = same_name(t.strip().lower())   # (a tag from a folder's name can be spelled the Mac's way)
                if t and ":" not in t and t not in LIBRARY_SKIP:
                    counts[t] += 1
    except (OSError, ValueError) as err:
        logger.info("Montage library index not used (%s): %s", path, err)
        counts = Counter()
    _library_cache[str(path)] = (key, counts)
    return counts


def vocabulary(info: dict, library: Optional[Counter] = None) -> dict:
    """Tag -> count, most used first: this folder's file tags (and folder tags) plus the
    library's. A ranking for autocomplete, not an exact census (the folder may also be in
    the library)."""
    counts = Counter(library or {})
    for tags in (info.get("files") or {}).values():
        counts.update(tags)
    counts.update(info.get("folder_tags") or [])
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
