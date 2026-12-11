"""Where Montage (the TouchDesigner player) is on this computer - UI-free.

Montage lives in its own folder, ``~/Dev/montage`` by default; its library index is in the
per-machine cache (``~/Library/Caches/Montage/library/index.json``). Montage says where its
files are in ``<home>/bridge/paths.py`` (``INDEX``). That file is loaded by path, never by
putting ``bridge/`` on ``sys.path`` (its module names would shadow ours).

Montage is optional: every function here answers None or a default when it is missing.

Home: $FPA_MONTAGE_ROOT (empty = no Montage), else the ``montage_home`` pref, else the
older ``montage_root`` pref, else ``default_home()``: ``~/Dev/montage``; on Windows also
``<system drive>/Dev/montage`` (``C:/Dev/montage``, where the PC keeps its clones).
"""

from __future__ import annotations

import importlib.util
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

HOME_ENV = "FPA_MONTAGE_ROOT"
HOME_PREF = "montage_home"
LEGACY_HOME_PREF = "montage_root"
DEFAULT_HOME = Path.home() / "Dev" / "montage"
# A Windows PC keeps its clones at the drive root (C:\Dev\montage) rather than in the user folder.
DRIVE_HOME = Path(Path.home().anchor or "C:\\") / "Dev" / "montage"
WINDOWS = os.name == "nt"
PATHS_FILE = Path("bridge") / "paths.py"
CACHE_INDEX = Path.home() / "Library" / "Caches" / "Montage" / "library" / "index.json"

_paths_cache: dict = {}


def home(prefs: Optional[dict] = None) -> Optional[Path]:
    """Montage's folder as configured (it may not exist); None when turned off."""
    prefs = prefs or {}
    if HOME_ENV in os.environ:
        value = os.environ[HOME_ENV].strip()
    elif prefs.get(HOME_PREF) is not None:
        value = str(prefs.get(HOME_PREF) or "").strip()
    elif prefs.get(LEGACY_HOME_PREF):
        value = str(prefs[LEGACY_HOME_PREF]).strip()
    else:
        return default_home()
    return Path(value).expanduser() if value else None


def default_home() -> Path:
    """Montage's folder when nothing is set: ``~/Dev/montage``. On Windows the first of
    ``~/Dev/montage`` and ``C:/Dev/montage`` that exists, else ``C:/Dev/montage``."""
    if not WINDOWS:
        return DEFAULT_HOME
    for candidate in (DEFAULT_HOME, DRIVE_HOME):
        if candidate.is_dir():
            return candidate
    return DRIVE_HOME


def _stamp(path: Path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def montage_paths(root: Optional[Path]):
    """Montage's ``bridge/paths.py`` loaded as a module, or None when it is missing or fails.
    Cached until that file (or Montage's ``montage.config.json``, which it reads) changes."""
    if root is None:
        return None
    path = Path(root) / PATHS_FILE
    key = (_stamp(path), _stamp(Path(root) / "montage.config.json"))
    if key[0] is None:
        return None
    cached = _paths_cache.get(str(path))
    if cached and cached[0] == key:
        return cached[1]
    module = None
    try:
        spec = importlib.util.spec_from_file_location("_fpa_montage_paths", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as e:  # noqa: BLE001 - Montage's file, any failure means "not usable"
        logger.warning(f"Montage's {path} could not be read: {e}")
        module = None
    _paths_cache[str(path)] = (key, module)
    return module


def index_path(prefs: Optional[dict] = None) -> Path:
    """Montage's library index: ``INDEX`` from its ``bridge/paths.py``, else the cache default."""
    module = montage_paths(home(prefs))
    value = getattr(module, "INDEX", None) if module is not None else None
    if isinstance(value, (str, os.PathLike)) and str(value):
        return Path(value).expanduser()
    return CACHE_INDEX
