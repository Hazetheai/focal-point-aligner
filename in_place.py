"""What a Work in place run needs to be finished later, when it is stopped - UI-free.

``export_in_place`` renders into ``<media folder>/.fpa_in_place``. While it renders, ``MARKER`` lies in that
folder and nothing else has changed: a run stopped there is thrown away. Before the first original moves,
``RECORD`` is written there (what every file was, what it becomes, focal_points.json as it was). It is
deleted last, so a run stopped in between is finished from it when the set is opened again.

- A file is known by its size and time (``stamp``), not by its name alone: ``0001_a.jpg`` can be one picture
  before the run and another one after it.
- The run holds ``folder_lock``. The system lets go of it when the process ends, however it ends, so a run
  still going is never taken for a stopped one (a process number can be in use again).
- The folder may be in Dropbox: a run of another computer (``computer``) is left alone.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from focal_merge import read_when_free, replace_when_free, when_free

STAGING = ".fpa_in_place"
MARKER = ".rendering"
RECORD = ".run.json"
VERSION = 1
_SYSTEM_FILES = (".DS_Store", "Thumbs.db", "desktop.ini")


class InPlaceStopped(ValueError, RuntimeError):
    """A run was stopped and is not finished; the text says why. (Opening a set reports a ValueError.)"""


def by_hand(staging) -> str:
    return (f"An earlier in-place export did not finish. Its files are in {staging}: "
            "move them back into the folder, then delete that folder.")


def stamp(path) -> Optional[list]:
    """[size, mtime in ns] of a file or link itself; None when there is none."""
    try:
        st = os.lstat(path)
    except OSError:   # not there, or a name that is too long
        return None
    return [st.st_size, st.st_mtime_ns]


def find(folder, name, wanted) -> Optional[Path]:
    """The file ``name`` (or ``name`` with _2, _3… when the name was taken) in ``folder`` with that stamp."""
    path, n = Path(folder) / name, 2
    while (found := stamp(path)) is not None:
        if found == wanted:
            return path
        path = Path(folder) / f"{Path(name).stem}_{n}{Path(name).suffix}"
        n += 1
    return None


def computer() -> dict:
    return {"name": socket.gethostname().split(".")[0], "id": f"{uuid.getnode():012x}"}


def other_computer(where) -> Optional[str]:
    """The name of the computer in a marker or record when it is not this one."""
    if not isinstance(where, dict) or not where.get("name"):
        return None
    here = computer()   # a Mac's name can change with the network, its id with the adapter
    return None if where["name"] == here["name"] or where.get("id") == here["id"] else str(where["name"])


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
    return (staging / RECORD).exists() or (marker is None and any(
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
        record = json.loads(read_when_free(path).decode("utf-8"))
        if record["version"] != VERSION:
            raise ValueError("written by another version of this app")
        return record
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise InPlaceStopped(f"{by_hand(staging)} (Its record cannot be used: {e})") from e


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
    staging.rmdir()


def close(staging) -> None:
    """Everything is in place: delete the record, then the folder (it stays when something else is in it)."""
    staging = Path(staging)
    for name in (MARKER, RECORD):   # the marker first: alone it would mean that nothing has changed yet
        when_free(lambda: (staging / name).unlink(missing_ok=True))
    try:
        for name in (f"{RECORD}.tmp", *_SYSTEM_FILES):
            (staging / name).unlink(missing_ok=True)
        staging.rmdir()
    except OSError:
        pass
