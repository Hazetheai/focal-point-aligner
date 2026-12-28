"""Who wrote a file, paths that still work on another machine, and the tools' registry - UI-free.

- ``app_version()``: the version in ``package.json`` (the one place it lives).
- ``written_meta()``: ``{"written_by": "Focal Point Aligner <version>", "written_at": <local ISO time with
  offset>}``, added to the ``_meta`` of every file this app writes for other tools
  (``focal_points.json``, ``fpa_export.json``, ``montage.json``).
- ``add_portable(d, key, path, base)``: next to an absolute path ``d[key]`` also store
  ``d[key + "_rel"]`` (relative to ``base``, the folder of the file being written, ``/`` separators) and,
  when the path is inside Dropbox, ``d[key + "_dropbox"]`` (``dropbox://<path inside Dropbox>``).
- ``resolve_stored(d, key, base)``: read such a path back: relative first, then ``dropbox://``, then the
  absolute path (the first one that exists; else the absolute one as written), like Montage's
  ``library.pick_path``.
- ``registry_status(tool_id)``: the shared tools' registry (vendored ``interop_registry.py``) as shown in
  Check setup. Never raises; a missing Dropbox or registry folder is ``found: False``.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

import interop_registry
from focal_merge import find_path, respell

APP_NAME = "Focal Point Aligner"
TOOL_ID = "aligner"
ROOT = Path(__file__).resolve().parent
REL_SUFFIX = "_rel"
DROPBOX_SUFFIX = "_dropbox"
DROPBOX_SCHEME = "dropbox://"

_version_cache: dict = {}
_dropbox_cache: dict = {}


def app_version() -> str:
    """This app's version from package.json ('' when it cannot be read)."""
    path = ROOT / "package.json"
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return ""
    if _version_cache.get("stamp") != stamp:
        try:
            version = str(json.loads(path.read_text(encoding="utf-8")).get("version") or "")
        except (OSError, ValueError, AttributeError):
            version = ""
        _version_cache.update(stamp=stamp, version=version)
    return _version_cache["version"]


def written_by() -> str:
    version = app_version()
    return f"{APP_NAME} {version}" if version else APP_NAME


def now_local_iso() -> str:
    """Local time with its UTC offset, e.g. 2026-12-11T14:03:22+01:00."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def written_meta() -> dict:
    return {"written_by": written_by(), "written_at": now_local_iso()}


# ---------------------------------------------------------------- portable paths

def dropbox_root() -> Optional[str]:
    """The Dropbox folder on this machine (real path), or None. Cached per environment override."""
    key = tuple(os.environ.get(k) for k in ("INTEROP_DROPBOX", "DROPBOX_ROOT", "MONTAGE_DROPBOX"))
    if key not in _dropbox_cache:
        try:
            root = interop_registry.dropbox_root()
        except Exception:  # noqa: BLE001 - never let a lookup break a save
            root = None
        _dropbox_cache.clear()
        _dropbox_cache[key] = os.path.realpath(root) if root else None
    return _dropbox_cache[key]


def relative_path(path, base) -> Optional[str]:
    """``path`` relative to the folder ``base`` with ``/`` separators; None when there is none
    (another drive on Windows)."""
    path, base = os.path.realpath(str(path)), os.path.realpath(str(base))
    try:
        rel = os.path.relpath(path, respell(base, path))
    except ValueError:
        return None
    return rel.replace(os.sep, "/")


def dropbox_path(path, root: Optional[str] = None) -> Optional[str]:
    """``dropbox://<inside>`` for a path inside Dropbox, else None."""
    root = root if root is not None else dropbox_root()
    if not root:
        return None
    real = os.path.realpath(str(path))
    root = str(respell(os.path.realpath(root), real))
    if real == root:
        return DROPBOX_SCHEME
    if not real.startswith(root.rstrip(os.sep) + os.sep):
        return None
    return DROPBOX_SCHEME + os.path.relpath(real, root).replace(os.sep, "/")


def add_portable(d: dict, key: str, path, base) -> dict:
    """Store ``path`` under ``key`` (absolute) plus ``key_rel`` and, inside Dropbox, ``key_dropbox``.
    Stale forms from an earlier write are removed."""
    d[key] = str(path)
    d.pop(key + REL_SUFFIX, None)
    d.pop(key + DROPBOX_SUFFIX, None)
    rel = relative_path(path, base)
    if rel is not None:
        d[key + REL_SUFFIX] = rel
    dbx = dropbox_path(path)
    if dbx is not None:
        d[key + DROPBOX_SUFFIX] = dbx
    return d


def drop_portable(d: dict, key: str) -> None:
    for k in (key, key + REL_SUFFIX, key + DROPBOX_SUFFIX):
        d.pop(k, None)


def resolve_stored(d: dict, key: str, base) -> Optional[Path]:
    """A path stored with ``add_portable``: the relative form (against ``base``), then the
    ``dropbox://`` form, then the absolute one; the first that exists (as it is spelled on this disk:
    ``find_path``), else the last given (the absolute path as written)."""
    if not isinstance(d, dict):
        return None
    candidates = []
    rel = d.get(key + REL_SUFFIX)
    if isinstance(rel, str) and rel:
        candidates.append(Path(os.path.normpath(os.path.join(str(base), *rel.split("/")))))
    dbx = d.get(key + DROPBOX_SUFFIX)
    if isinstance(dbx, str) and dbx.startswith(DROPBOX_SCHEME):
        root = dropbox_root()
        if root:
            candidates.append(Path(interop_registry.resolve(dbx, root)))
    absolute = d.get(key)
    if isinstance(absolute, str) and absolute:
        candidates.append(Path(absolute))
    for c in map(find_path, candidates):
        if c.exists():
            return c
    return candidates[-1] if candidates else None  # as Montage's pick_path: the absolute one as written


# ---------------------------------------------------------------- the tools' registry

REGISTRY_NOT_FOUND = "registry not found"


def registry_status(tool_id: str = TOOL_ID) -> dict:
    """``{found, summary, flags: [{level, tool, text}], folder}`` for Check setup. ``flags`` holds only
    'update' / 'incompatible'. Never raises."""
    try:
        folder = interop_registry.registry_dir()
        if not folder or not os.path.isdir(folder):
            return {"found": False, "summary": REGISTRY_NOT_FOUND, "flags": [], "folder": folder}
        reg = interop_registry.load(folder)
        flags = [f for f in interop_registry.check(tool_id, reg) if f.get("level") in ("update", "incompatible")]
        return {
            "found": True,
            "summary": interop_registry.summary(tool_id, reg),
            "flags": flags,
            "folder": folder,
        }
    except Exception as e:  # noqa: BLE001
        return {"found": False, "summary": f"{REGISTRY_NOT_FOUND} ({e.__class__.__name__})", "flags": [], "folder": None}
