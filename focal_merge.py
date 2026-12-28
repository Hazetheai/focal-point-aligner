"""focal_points.json written by more than one program - UI-free (no OpenCV).

DepthSeg Studio, the phone app and a second Aligner window can write the same
``focal_points.json``. The core remembers the file's stamp when it reads or writes it; when the
stamp has changed by the next save it merges with what is on disk (``merge_focal_data``) instead
of overwriting it. ``project.py`` uses the same merge to refresh a working copy whose source
changed.

Three-way, against ``base`` (the file as this side last read or wrote it):

- per-file entries: an entry this side did not change takes the other writer's version; one only
  this side changed keeps ours; one both changed is a conflict: this side's Aligner keys
  (``OWN_ENTRY_KEYS``) win, the other writer's other keys are kept. Compared without ``timestamp``,
  the picture size and default values (``canon_entry``), so rewriting an entry is not an edit;
- top-level keys of other tools (``_``-prefixed, e.g. ``_depthseg_focus``) and unknown ``_meta``
  keys: three-way; when both changed the other tool's value is kept (it owns them);
- the Aligner's own top-level and ``_meta`` keys: ``top="ours"`` keeps ours (the core: the open
  session is what the user sees; a key the other writer changed is reported as ``kept``);
  ``top="merge"`` merges them three-way too (conflicts reported), except ``current_idx`` and
  ``written_by`` / ``written_at``, which stay ours.
"""

from __future__ import annotations

import os
import threading
import time
import unicodedata
from pathlib import Path

# What this app writes into focal_points.json; anything else came from another tool and is kept on save.
OWN_META_KEYS = {
    "version", "target_width", "target_height", "source_folder", "default_framing", "in_place_exported",
    "source_folder_rel", "source_folder_dropbox", "written_by", "written_at",
}
OWN_ENTRY_KEYS = {
    "timestamp", "focal_x", "focal_y", "original_width", "original_height", "auto_center", "crop_scale",
    "flip_h", "flip_v", "framing", "place_x", "place_y", "trim", "hold_frames", "media_kind",
    "in_frame", "out_frame", "work_frame", "fps", "frame_count", "keyframes", "from_clip", "from_frame",
}
# Top-level keys that are not per-file entries.
OWN_TOP_KEYS = {
    "original_names",
    "alignment_mode", "preview_state", "discarded", "current_idx", "duplicates",
    "order", "_meta", "arrangements", "arrangement_active",
    "arrangement_reversed", "arrangement_methods", "arrangement_modified", "_absent",
}
ALWAYS_OURS_TOP = {"current_idx", "_absent"}
ALWAYS_OURS_META = {"written_by", "written_at"}

ENTRY_NOISE = {"timestamp", "original_width", "original_height"}
ENTRY_DEFAULTS = {"flip_h": False, "flip_v": False, "auto_center": False, "crop_scale": 1.0}

_MISSING = object()


def file_stamp(path):
    """(inode, mtime_ns, size) of a file, None when it is missing. An atomic replace by any writer
    gives the file a new inode, so even a same-size write within one mtime tick is seen."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


# Windows refuses to open or replace a file while another thread or program (a save going on, Dropbox, a
# virus scanner) has it open. That passes in a moment, and must not read as "empty" or lose a save.
WAITS = (0.02, 0.05, 0.1, 0.2, 0.4)
# Held from looking at a focal_points.json until the new one is in place, by everything here that rewrites
# one: a preview thread's late save must not put back what a refresh or a rename has just changed.
WRITE_LOCK = threading.RLock()


def when_free(action):
    for wait in WAITS:
        try:
            return action()
        except PermissionError:
            time.sleep(wait)
    return action()


def read_when_free(path) -> bytes:
    """The file's bytes, trying again for a moment while it is locked; then the OSError."""
    def read():
        with open(path, "rb") as f:
            return f.read()
    return when_free(read)


def replace_when_free(src, dest) -> None:
    """``os.replace``, trying again for a moment while ``dest`` is open elsewhere; then the OSError."""
    when_free(lambda: os.replace(src, dest))


def same_name(name) -> str:
    """A name for comparing: a Mac may spell "ü" as two characters where Dropbox and Windows use one."""
    return unicodedata.normalize("NFC", name)


def spelled_as(files):
    """A function: a name from elsewhere -> the one of ``files`` (names on this disk) it stands for, the name
    itself when there is none. The exact spelling goes first: a folder on Windows can hold both."""
    files = set(files)
    here = {same_name(n): n for n in files}
    return lambda name: name if not isinstance(name, str) or name in files else here.get(same_name(name), name)


def disk_paths():
    """A function: a path -> the same path with its last name spelled as in its folder. A folder is listed once."""
    listed: dict = {}

    def on_disk(path) -> Path:
        path = Path(path)
        if path.name.isascii():
            return path
        if path.parent not in listed:
            try:
                listed[path.parent] = spelled_as(os.listdir(path.parent))
            except OSError:
                listed[path.parent] = spelled_as(())
        return path.with_name(listed[path.parent](path.name))
    return on_disk


def find_path(path) -> Path:
    """``path``, or where it is when this disk has names in it spelled the other way."""
    path = Path(path)
    if str(path).isascii() or path == path.parent or path.exists():
        return path
    return disk_paths()(find_path(path.parent) / path.name)


def same_path(a, b) -> bool:
    """Whether two paths are one place, whichever way their names are spelled."""
    a, b = Path(a), Path(b)
    if a == b:
        return True
    if Path(same_name(str(a))) != Path(same_name(str(b))):
        return False
    try:
        return os.path.samefile(a, b)
    except OSError:     # one is not there: no two folders of that name
        return True


def respell(folder, like) -> Path:
    """``folder`` with the folders it shares with ``like`` spelled as there, so that the two can be compared."""
    a, b = Path(folder).parts, Path(like).parts
    for n in range(min(len(a), len(b)), 0, -1):
        if a[:n] == b[:n]:
            break
        if same_path(Path(*a[:n]), Path(*b[:n])):
            return Path(*b[:n], *a[n:])
    return Path(folder)


def folded(name) -> str:
    """A name for asking whether it is taken: on a Mac or Windows disk "Küche" and "küche" are one."""
    return same_name(name).lower()


def _join_entries(mine, other):
    """One file's two entries, written on two computers, as one: the focal point (with all that belongs to it)
    of the later one, one set by hand before the automatic middle, and the keys other tools wrote in either."""
    if not isinstance(mine, dict) or not isinstance(other, dict):
        return mine if isinstance(mine, dict) or not isinstance(other, dict) else other
    old, new = sorted((other, mine), key=lambda e: (
        "focal_x" in e, not e.get("auto_center"), str(e.get("timestamp") or "")))
    return {**{k: v for k, v in old.items() if k not in OWN_ENTRY_KEYS}, **new}


def match_names(data: dict, files) -> dict:
    """focal_points.json's content with its file names spelled as in ``files`` (the names on this disk),
    so what another computer wrote for "Grüße.jpg" is found here too. A file written down in both spellings
    comes out once."""
    files = set(files)
    fix = spelled_as(files)

    def fix_list(names):
        have, out = {n for n in names if isinstance(n, str)}, []
        for n in names:
            name = fix(n)
            if name != n:
                if name in have:
                    continue
                have.add(name)
            out.append(name)
        return out

    def fix_keys(d):
        return {k if fix(k) in d else fix(k): v for k, v in d.items()}

    if not isinstance(data, dict) or not any(not k.isascii() for k in (*files, *data)):
        return data
    out = {k: v for k, v in data.items() if not is_entry_key(k)}
    entries = [(k, v) for k, v in data.items() if k not in out]
    for k, v in sorted(entries, key=lambda e: fix(e[0]) != e[0]):   # spelled as here first
        name = fix(k)
        out[name] = _join_entries(out[name], v) if name in out else v
    for key in ("order", "discarded"):
        if isinstance(out.get(key), list):
            out[key] = fix_list(out[key])
    if isinstance(out.get("arrangements"), dict):
        out["arrangements"] = {slot: fix_list(names) if isinstance(names, list) else names
                               for slot, names in out["arrangements"].items()}
    if isinstance(out.get("original_names"), dict):
        out["original_names"] = fix_keys(out["original_names"])
    if isinstance(out.get("_absent"), dict):
        out["_absent"] = {slot: {fix(n): fix(before) for n, before in places.items()}
                          for slot, places in out["_absent"].items() if isinstance(places, dict)}
    return out


def weave_absent(names, before) -> list:
    """``names`` with the ones in ``before`` (name -> the name it came after, None = first) put back
    in their places."""
    out = list(names)
    for name, prev in before.items():
        if name in out:
            continue
        seen = set()
        while prev in before and prev not in out and prev not in seen:
            seen.add(prev)
            prev = before[prev]
        out.insert(0 if prev is None else out.index(prev) + 1 if prev in out else len(out), name)
    return out


def is_entry_key(key) -> bool:
    return isinstance(key, str) and not key.startswith("_") and key not in OWN_TOP_KEYS


def canon_entry(entry):
    """An entry as compared for edits: no timestamp / picture size, default values left out."""
    if not isinstance(entry, dict):
        return entry
    return {
        k: v for k, v in entry.items()
        if k not in ENTRY_NOISE and not (k in ENTRY_DEFAULTS and v == ENTRY_DEFAULTS[k])
    }


def _eq(a, b, canon=None):
    if a is _MISSING or b is _MISSING:
        return a is b
    if canon:
        return canon(a) == canon(b)
    return a == b


def _three_way(b, o, t, canon=None):
    """(value, how): how is 'same', 'ours', 'theirs' or 'conflict' (value = ours)."""
    if _eq(o, t, canon):
        return o, "same"
    if _eq(o, b, canon):
        return t, "theirs"
    if _eq(t, b, canon):
        return o, "ours"
    return o, "conflict"


def _ordered_keys(*dicts):
    seen = {}
    for d in dicts:
        for k in d:
            seen.setdefault(k, None)
    return list(seen)


def _merge_meta(b, o, t, top, report):
    b = b if isinstance(b, dict) else {}
    o = o if isinstance(o, dict) else {}
    t = t if isinstance(t, dict) else {}
    out = {}
    for k in _ordered_keys(o, t, b):
        bv, ov, tv = b.get(k, _MISSING), o.get(k, _MISSING), t.get(k, _MISSING)
        if k in OWN_META_KEYS:
            if top == "merge" and k not in ALWAYS_OURS_META:
                v, how = _three_way(bv, ov, tv)
                if how == "theirs":
                    report["taken"].append(f"_meta.{k}")
                elif how == "conflict":
                    report["conflicts"].append(f"_meta.{k}")
            else:
                v = ov
                if k not in ALWAYS_OURS_META and not _eq(tv, bv) and not _eq(tv, ov):
                    report["kept"].append(f"_meta.{k}")
        else:  # another tool's
            v, how = _three_way(bv, ov, tv)
            if how == "conflict":
                v = tv
            if how in ("theirs", "conflict"):
                report["foreign"].append(f"_meta.{k}")
        if v is not _MISSING:
            out[k] = v
    return out


def merge_focal_data(base, ours, theirs, top="ours"):
    """Merge ``ours`` (what this side would write) with ``theirs`` (on disk now), both changed from
    ``base``. Returns ``(merged, report)``; report lists ``taken`` (entries / keys from theirs),
    ``conflicts`` (both changed; see the module doc for who wins), ``kept`` (own keys theirs changed,
    ours kept: ``top="ours"``) and ``foreign`` (other tools' top-level / ``_meta`` keys taken)."""
    base = base if isinstance(base, dict) else {}
    ours = ours if isinstance(ours, dict) else {}
    theirs = theirs if isinstance(theirs, dict) else {}
    report = {"taken": [], "conflicts": [], "kept": [], "foreign": []}
    merged = {}
    for k in _ordered_keys(ours, theirs, base):
        b, o, t = base.get(k, _MISSING), ours.get(k, _MISSING), theirs.get(k, _MISSING)
        if k == "_meta":
            v = _merge_meta(b, o, t, top, report)
        elif k in OWN_TOP_KEYS:
            if top == "merge" and k not in ALWAYS_OURS_TOP:
                v, how = _three_way(b, o, t)
                if how == "theirs":
                    report["taken"].append(k)
                elif how == "conflict":
                    report["conflicts"].append(k)
            else:
                v = o
                if k not in ALWAYS_OURS_TOP and not _eq(t, b) and not _eq(t, o):
                    report["kept"].append(k)
        elif isinstance(k, str) and k.startswith("_"):  # another tool's top-level key
            v, how = _three_way(b, o, t)
            if how == "conflict":
                v = t
            if how in ("theirs", "conflict"):
                report["foreign"].append(k)
        else:  # one file's entry
            v, how = _three_way(b, o, t, canon_entry)
            if how == "theirs":
                report["taken"].append(k)
            elif how == "conflict":
                report["conflicts"].append(k)
                if isinstance(o, dict) and isinstance(t, dict):
                    v = {**{fk: fv for fk, fv in t.items() if fk not in OWN_ENTRY_KEYS},
                         **{ok: ov for ok, ov in o.items() if ok in OWN_ENTRY_KEYS}}
        if v is not _MISSING:
            merged[k] = v
    return merged, report


def describe(report, writer=None) -> str:
    """One plain sentence about a merge ('' when nothing of the other writer's was involved)."""
    who = writer or "another program"
    taken = [k for k in report.get("taken", []) if is_entry_key(k)]
    conflicts = [k for k in report.get("conflicts", []) if is_entry_key(k)]
    parts = []
    if taken:
        parts.append(f"took its changes for {_names(taken)}")
    if conflicts:
        parts.append(f"kept your edits for {_names(conflicts)} (its other keys kept)")
    if report.get("foreign"):
        parts.append("kept its own data (" + ", ".join(report["foreign"][:3]) + ")")
    if report.get("kept"):
        parts.append("kept this window's " + ", ".join(report["kept"][:3]))
    if not parts:
        return ""
    return f"focal_points.json was changed by {who} while this set was open: " + "; ".join(parts) + "."


def _names(names, limit=3):
    shown = ", ".join(names[:limit])
    more = len(names) - limit
    return shown + (f" and {more} more" if more > 0 else "")
