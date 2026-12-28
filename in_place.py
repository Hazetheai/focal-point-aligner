"""What a Work in place run needs to be finished later, when it is stopped - UI-free.

``export_in_place`` renders into ``<media folder>/.fpa_in_place``. While it renders, ``MARKER`` lies in that
folder and nothing else has changed: a run stopped there is thrown away. Before the first original moves,
``RECORD`` is written there (what every file was, what it becomes, focal_points.json as it was). It is
deleted last, so a run stopped in between is finished from it when the set is opened again.

- A file is known by its size and time (``stamp``), not by its name alone: ``0001_a.jpg`` can be one picture
  before the run and another one after it.
- The run holds ``folder_lock``. The system lets go of it when the process ends, however it ends, so a run
  still going is never taken for a stopped one (a process number can be in use again).
- The folder may be in Dropbox: a run of another computer (``computer``) is left alone, and a file that came
  through Dropbox has its time in whole seconds (``same_file``).
- What cannot be told is left to the person: an empty folder ``FINISH`` in the media folder says to finish
  here, and without what is missing (``may_finish``).

An ordinary export (``export_aligned``) uses less of this: it renders into ``<export folder>/.fpa_export`` and
moves the files out when all are rendered. Stopped before that, the export of before is as it was. While they
move, and for as long as one is missing, ``PLACING`` lies in there: that export is not whole (``export_unfinished``).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sys
import tempfile
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Optional

from focal_merge import disk_paths, read_when_free, replace_when_free, when_free

STAGING = ".fpa_in_place"
MARKER = ".rendering"
RECORD = ".run.json"
FINISH = "finish work in place"
EXPORT_STAGING = ".fpa_export"
PLACING = ".placing"
VERSION = 1
_SYSTEM_FILES = (".DS_Store", "Thumbs.db", "desktop.ini")


class InPlaceStopped(ValueError, RuntimeError):
    """A run was stopped and is not finished; the text says why. (Opening a set reports a ValueError.)"""


def by_hand(staging) -> str:
    hidden = " (hidden: Cmd + Shift + . shows it in the Finder)" if sys.platform == "darwin" else ""
    return (f"An earlier in-place export did not finish. Its files are in {staging}{hidden}: move them back into the "
            "folder (keep both when a name is taken, replace nothing), then delete that folder.")


def ask_to_finish(folder) -> str:
    return f'make an empty folder named "{FINISH}" in {folder} and open the set again.'


def may_finish(folder) -> bool:
    """The person made the empty folder a message asked for (``ask_to_finish``)."""
    try:
        return all(name in _SYSTEM_FILES for name in os.listdir(Path(folder) / FINISH))
    except OSError:
        return False


def stamp(path) -> Optional[list]:
    """[size, mtime in ns] of a file or link itself; None when there is none."""
    try:
        st = os.lstat(path)
    except OSError:   # not there, or a name that is too long
        return None
    return [st.st_size, st.st_mtime_ns]


def forget_answer(folder) -> None:
    """Remove the person's empty folder: the next stopped run asks again."""
    if may_finish(folder):
        for name in _SYSTEM_FILES:
            (Path(folder) / FINISH / name).unlink(missing_ok=True)
        (Path(folder) / FINISH).rmdir()


def same_file(there, wanted) -> bool:
    """Whether a stamp on disk is the recorded one; Dropbox brings a file with its time in whole seconds."""
    if not there or not wanted or there[0] != wanted[0]:
        return False
    return there[1] == wanted[1] or (there[1] % 10**9 == 0 and abs(there[1] - wanted[1]) < 10**9)


def find(folder, name, wanted, on_disk=None) -> Optional[Path]:
    """The file ``name`` (or ``name`` with _2, _3… when the name was taken) in ``folder`` with that stamp.
    ``on_disk``: ``focal_merge.disk_paths()``, for a name the other computer may have spelled its own way."""
    on_disk = on_disk or disk_paths()
    path, n = on_disk(Path(folder) / name), 2
    while (found := stamp(path)) is not None or n == 2:   # (what had taken the name can be gone by now)
        if same_file(found, wanted):
            return path
        path = on_disk(Path(folder) / f"{Path(name).stem}_{n}{Path(name).suffix}")
        n += 1
    return None


@lru_cache(maxsize=1)
def _machine_id() -> str:
    """What stays the same for this computer ("" when the system does not say). Not its network address: a
    Mac's, like its name, is another one in the next network."""
    try:
        if os.name == "nt":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                raw = str(winreg.QueryValueEx(key, "MachineGuid")[0]).encode()
        elif sys.platform == "darwin":
            import ctypes
            buf = (ctypes.c_ubyte * 16)()
            if ctypes.CDLL(None).gethostuuid(buf, (ctypes.c_long * 2)(5, 0)) != 0:
                return ""
            raw = bytes(buf)
        else:
            raw = Path("/etc/machine-id").read_bytes().strip()
    except (OSError, AttributeError, ImportError):
        return ""
    return hashlib.sha256(raw).hexdigest()[:12]


def computer() -> dict:
    return {"name": socket.gethostname().split(".")[0], "id": _machine_id()}


def other_computer(where) -> Optional[str]:
    """The name of the computer in a marker or record when it is not this one."""
    if not isinstance(where, dict) or not where.get("name"):
        return None
    here = computer()
    key = "id" if where.get("id") and here["id"] else "name"
    return None if where[key] == here[key] else str(where["name"])


@contextmanager
def folder_lock(folder):
    """True while this process alone works on ``folder``, False when another one (or window) does."""
    st = os.stat(folder)
    path = Path(tempfile.gettempdir()) / f"fpa-in-place-{st.st_dev:x}-{st.st_ino:x}.lock"
    with open(path, "a+b") as f:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def unfinished(folder) -> bool:
    """Whether a stopped run can still have pictures of ``folder`` in its own folder (renders alone do not count)."""
    staging = Path(folder) / STAGING
    if not staging.is_dir():
        return False
    marker = read_marker(staging)
    return (staging / RECORD).exists() or bool(marker and marker.get("moving")) or (marker is None and any(
        not name.startswith(".") for name in os.listdir(staging)))


def write_record(staging, record) -> None:
    tmp = Path(staging) / f"{RECORD}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(record, f)
        f.flush()
        os.fsync(f.fileno())
    replace_when_free(tmp, Path(staging) / RECORD)


def read_record(staging) -> Optional[dict]:
    path = Path(staging) / RECORD
    if not path.is_file():
        return None
    try:
        raw = read_when_free(path)
    except OSError as e:   # in use, or online-only without a network: that passes
        raise InPlaceStopped(f"An earlier in-place export did not finish, and its record cannot be read now: {e}. "
                             "Nothing was changed. Open the set again in a moment.") from e
    try:
        record = json.loads(raw.decode("utf-8"))
        if record["version"] != VERSION:
            raise ValueError("written by another version of this app")
        return record
    except (ValueError, KeyError, TypeError) as e:
        raise InPlaceStopped(f"{by_hand(staging)} (Its record cannot be used: {e})") from e


def write_marker(staging, moving=False) -> None:
    """``moving``: from here on ``staging`` can hold originals, so the marker no longer says to throw it away."""
    (Path(staging) / MARKER).write_text(json.dumps({**computer(), "moving": moving}), encoding="utf-8")


def read_marker(staging) -> Optional[dict]:
    """The computer that renders into ``staging`` ({} when it does not say), None without a marker."""
    path = Path(staging) / MARKER
    if not path.is_file():
        return None
    try:
        where = json.loads(read_when_free(path).decode("utf-8"))
    except (OSError, ValueError):
        where = None
    return where if isinstance(where, dict) else {}


def throw_away(staging) -> None:
    """Delete ``staging`` and the renders in it, the marker last: stopped here, it still says what they are."""
    staging = Path(staging)
    for path in staging.iterdir():
        if path.name != MARKER:
            shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
    (staging / MARKER).unlink(missing_ok=True)
    when_free(staging.rmdir)


def close(staging) -> None:
    """Everything is in place: delete the record, then the folder (it stays when something else is in it)."""
    staging = Path(staging)
    forget_answer(staging.parent)
    for name in (MARKER, RECORD):   # the marker first: alone it would mean that nothing has changed yet
        when_free(lambda: (staging / name).unlink(missing_ok=True))
    try:
        for name in (f"{RECORD}.tmp", *_SYSTEM_FILES):
            (staging / name).unlink(missing_ok=True)
        when_free(staging.rmdir)
    except OSError:
        pass


def export_unfinished(folder) -> bool:
    """Whether the numbered files in an export folder are not all of one whole export."""
    return (Path(folder) / EXPORT_STAGING / PLACING).exists()


def clear_export(folder, whole=False) -> None:
    """Delete the renders of a stopped export; only a ``whole`` one takes ``PLACING`` away too."""
    staging = Path(folder) / EXPORT_STAGING
    if not staging.is_dir():
        return
    for path in staging.iterdir():
        if path.name != PLACING:
            when_free(lambda: shutil.rmtree(path) if path.is_dir() and not path.is_symlink()
                      else path.unlink(missing_ok=True))
    if whole:
        when_free(lambda: (staging / PLACING).unlink(missing_ok=True))
    if not export_unfinished(folder):
        try:
            when_free(staging.rmdir)
        except OSError:   # still in use: it is empty and says nothing about the export; the next one takes it away
            pass
