"""Format versions of the files other tools also write - UI-free.

The tools' shared rule (td-interop ``contracts/CONTRACTS.md``, "Versions"; the same three lines as
``contract_check.version_check``): a reader accepts the version it knows (a file with no version is the
first one); a newer **minor** version it reads as far as it goes and says so, and a writer keeps that
version and every key it does not know; another **major** version, or another format, it may read but
never writes over.

    status, text = check("fpa.focal", data)    # "ok" | "newer" | "unknown", a sentence for people
"""

from __future__ import annotations

import re

# contract id -> (file name, where the version is, the major version this app writes, where the format is)
CONTRACTS = {
    "fpa.focal": ("focal_points.json", ("_meta", "version"), 2, None),
    "montage.sidecar": ("montage.json", ("_meta", "version"), 0, ("_meta", "format")),
}
OK, NEWER, UNKNOWN = "ok", "newer", "unknown"


def _get(data, keys):
    for k in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(k)
    return data


def check(contract_id: str, data) -> tuple[str, str]:
    """``(status, text)``: ``ok`` (a version this app knows; text ""), ``newer`` (a newer minor
    version: read and write it, keeping what this app does not know) or ``unknown`` (another major
    version or format: never write over it)."""
    name, ver_key, major_known, fmt_key = CONTRACTS[contract_id]
    if not isinstance(data, dict):
        return UNKNOWN, f"{name} is not a JSON object"
    if fmt_key is not None:
        fmt = _get(data, fmt_key)
        if fmt is not None and fmt != contract_id:
            return UNKNOWN, (f"{name} is a {fmt!r} file, not {contract_id}: this app does not change it")
    ver = _get(data, ver_key)
    if ver is None:
        return OK, ""
    m = re.match(r"^\s*(\d+)(?:\.(\d+))?", str(ver))
    if not m or isinstance(ver, bool):
        return UNKNOWN, f"{name} has version {ver!r}, which is not a version: this app does not change it"
    major, minor = int(m.group(1)), int(m.group(2) or 0)
    if major != major_known:
        return UNKNOWN, (f"{name} is version {ver} (written by another or newer program); this app writes "
                         f"version {major_known}.x, so it reads the file but does not change it")
    if minor > 0:
        return NEWER, (f"{name} is version {ver}, newer than this app's {major_known}.0: read as far as "
                       "it goes; keys this app does not know are kept")
    return OK, ""
