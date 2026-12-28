"""Files other tools mark as data, not pictures, so the Aligner leaves them out of a folder.

DepthSeg Studio's results hold movies that store numbers as pixels (distance.mp4, velocity_*.mp4, 5-9 GB each).
Two places say which ones they are:

- ``montage.json`` beside the media: ``skip`` lists glob patterns relative to that folder;
- ``depthseg_manifest.json`` at the top of a results folder: each asset's ``role``; only ``picture`` and
  ``matte`` are media to look at. Sequence paths use ``#`` runs for the frame number.
"""

from __future__ import annotations

import json
import os
import re
from fnmatch import fnmatch
from pathlib import Path

from focal_merge import same_name

MANIFEST_NAME = "depthseg_manifest.json"
MANIFEST_FORMAT = "depthseg.manifest"
MEDIA_ROLES = {"picture", "matte"}
_MANIFEST_DEPTH = 3  # the manifest sits at most this many folders above the media


def _read_json(path: Path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _sidecar_globs(folder: Path) -> list[str]:
    data = _read_json(folder / "montage.json")
    skip = data.get("skip") if data else None
    return [str(g) for g in skip if isinstance(g, str)] if isinstance(skip, list) else []


def _manifest_globs(folder: Path) -> list[str]:
    """Globs (relative to ``folder``) of manifest assets whose role is not a picture or a matte."""
    top = folder
    for _ in range(_MANIFEST_DEPTH + 1):
        manifest = top / MANIFEST_NAME
        if manifest.is_file():
            data = _read_json(manifest)
            if not data or data.get("format") != MANIFEST_FORMAT:
                return []
            try:
                prefix = folder.relative_to(top).as_posix()
            except ValueError:
                return []
            prefix = "" if prefix == "." else prefix + "/"
            globs = []
            for asset in data.get("assets") or []:
                if not isinstance(asset, dict) or asset.get("role") in MEDIA_ROLES:
                    continue
                path, inside = str(asset.get("path") or ""), prefix
                if not path.startswith(inside):   # "ü" can be spelled the other computer's way
                    path, inside = same_name(path), same_name(prefix)
                if not path.startswith(inside):
                    continue
                rest = path[len(inside):]
                if rest and "/" not in rest:
                    globs.append(re.sub(r"#+", "*", rest))
            return globs
        if top.parent == top:
            break
        top = top.parent
    return []


def data_file_filter(folder):
    """A function name -> True for files in ``folder`` that other tools say are data, not media."""
    folder = Path(folder)
    globs = _sidecar_globs(folder) + _manifest_globs(folder)
    if not globs:
        return lambda name: False

    def is_data(name):
        if any(fnmatch(name, g) for g in globs):
            return True
        plain = same_name(name)     # the glob may come from the other computer (``same_name``)
        if name.isascii() or not any(fnmatch(plain, same_name(g)) for g in globs):
            return False
        # Unless it means another file here, whose name differs in nothing else.
        return not any(n != name and same_name(n) == plain and any(fnmatch(n, g) for g in globs)
                       for n in os.listdir(folder))
    return is_data
