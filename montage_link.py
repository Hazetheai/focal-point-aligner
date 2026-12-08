"""Hand a set to Montage (TouchDesigner montage player) - UI-free.

Montage's web UI (``<montage>/bridge/webui.py``, port 9890 or the next free one) opens its
Make form filled in from the URL: ``#/make/cut?folder=…&arrangement=…&use=…&name=…``
(its RouteForm takes any field of the route as a parameter). Nothing here changes Montage;
when it is not installed the Aligner simply shows no Montage button.

Where Montage is: $FPA_MONTAGE_ROOT, else the ``montage_root`` pref, else two folders up
from Montage's library index (``tags.library_index_path``), when that folder holds
``bridge/webui.py``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

import tags as montage_tags

WEBUI = Path("bridge") / "webui.py"
PORTS = range(9890, 9900)
ROUTE = "cut"  # "Cut it yourself": folder, arrangement, music, a first draft, then tap the cuts
_NAME_BAD = re.compile(r"[^A-Za-z0-9_.-]+")


def montage_root(prefs: Optional[dict] = None) -> Optional[Path]:
    prefs = prefs or {}
    candidates = []
    env = os.environ.get("FPA_MONTAGE_ROOT")
    if env is not None:
        candidates.append(env)
    elif prefs.get("montage_root"):
        candidates.append(prefs["montage_root"])
    else:
        index = montage_tags.library_index_path(prefs)
        if index is not None:
            candidates.append(str(Path(index).parent.parent))
    for c in candidates:
        if not c:
            continue
        root = Path(c).expanduser()
        if (root / WEBUI).is_file():
            return root
    return None


def find_webui(root: Optional[Path] = None, timeout: float = 0.4) -> Optional[int]:
    """Port of a running Montage web UI (the one for ``root`` when several answer)."""
    import httpx

    found = None
    for port in PORTS:
        try:
            r = httpx.get(f"http://127.0.0.1:{port}/api/info", timeout=timeout)
            info = r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            continue
        if not isinstance(info, dict) or "root" not in info:
            continue
        if root is None or _same(info.get("root"), root):
            return port
        found = found or port
    return found


def _same(a, b) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except (OSError, TypeError):
        return False


def _python(root: Path) -> str:
    """Montage's own venv when it has one (its scripts are standard library + numpy)."""
    for p in (root / ".venv" / "bin" / "python3", root / ".venv" / "Scripts" / "python.exe"):
        if p.is_file():
            return str(p)
    return shutil.which("python3") or shutil.which("python") or sys.executable


def start_webui(root: Path, wait: float = 10.0) -> Optional[int]:
    """Start Montage's web UI (detached, it outlives the Aligner) and wait for it to answer."""
    log = open(Path(tempfile.gettempdir()) / "montage_webui_from_fpa.log", "w", encoding="utf-8")
    try:
        subprocess.Popen(
            [_python(root), str(root / WEBUI), "--port", str(PORTS.start)],
            cwd=str(root / WEBUI.parent), stdout=log, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, start_new_session=True,
        )
    finally:
        log.close()
    end = time.monotonic() + wait
    while time.monotonic() < end:
        port = find_webui(root, timeout=0.3)
        if port:
            return port
        time.sleep(0.3)
    return None


def finds_workdir(folder) -> bool:
    """Whether Montage links ``folder`` to an Aligner working directory: its ``find_workdir``
    looks only at the folder and its parent for ``.fpa/sets`` (bridge/library.py)."""
    folder = Path(folder)
    return any((c / ".fpa" / "sets").is_dir() for c in (folder, folder.parent))


def folder_for(input_folder, output_folder, virtual_media: bool, has_export: bool):
    """The folder to hand Montage so it finds the Aligner's order, and a note when it cannot.
    Plain folders keep focal_points.json beside the media (Montage reads it there). A set
    inside the working directory links through its parent. A set added from elsewhere links
    only through its export folder ``<workdir>/<set>_aligned``; Montage maps those files back
    to the originals when ``use=source``."""
    if not virtual_media or finds_workdir(input_folder):
        return Path(input_folder), None
    if has_export:
        return Path(output_folder), None
    return Path(input_folder), ("This folder is outside the working directory, so Montage finds "
                                "its order only after an export; until then it plays the files by name")


def sequence_name(text: str) -> str:
    """A name Montage accepts (letters, digits, _ - .; starting with a letter or digit)."""
    name = _NAME_BAD.sub("_", str(text or "")).strip("_.-")[:80]
    return name or "aligner_set"


def make_url(port: int, folder, arrangement: Optional[str] = None, use: str = "source",
             name: Optional[str] = None) -> str:
    params = {"folder": str(folder), "use": use, "name": sequence_name(name or Path(folder).name)}
    if arrangement and arrangement != "original":
        params["arrangement"] = arrangement
    return f"http://127.0.0.1:{port}/#/make/{ROUTE}?{urlencode(params)}"
