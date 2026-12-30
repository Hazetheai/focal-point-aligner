"""New things from the phone, without the phone app's zip in hand - UI-free.

Two places are looked at:

- the **phone folder**: where Image Capture (Mac), the Photos app or Explorer (Windows) puts what comes off
  the phone by cable. Its new photos and clips are offered by day; each day becomes a set in the working
  directory (copies; HEIC photos become JPEG). Voice recordings go to the voice folder, for Live.
- **Downloads**: sets sent by the phone app (zips whose focal_points.json says ``made_on: phone``).

The phone folder and Downloads are only read. What was added is remembered per computer in a small ledger
(``phone_imports.json`` beside the prefs), by contents, so it is offered once.
"""

from __future__ import annotations

import json
import filecmp
import logging
import os
import re
import shutil
import struct
import threading
import unicodedata
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path

from aligner_core import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
from focal_merge import respell
from project import (ARCHIVE_STATE_FILES, PROJECT_FILE, Project, archive_files, archive_first, archive_name,
                     open_archive, _archive_members, _archive_set_name, _UNSAFE_NAME,
                     rename_when_free)
from tags import is_online_only

logger = logging.getLogger(__name__)

HEIC_EXTENSIONS = {".heic", ".heif", ".hif"}
VOICE_EXTENSIONS = {".m4a", ".qta", ".wav", ".aif", ".aiff", ".mp3", ".aac", ".caf", ".flac"}
# Beside photos on an iPhone or a camera, never media themselves: not worth a mention.
SILENT_EXTENSIONS = {".aae", ".xmp", ".thm", ".lrv", ".ini", ".db", ".json", ".txt", ".ds_store"}
_HEIC_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"}
LEDGER_NAME = "phone_imports.json"
_SENT_IN_PARTS = re.compile(r" at \d\d\.\d\d\.zip\.001$")   # as the phone app names them
VOICE_FOLDER_NAME = "Voice for Live"
MAX_DEPTH = 8                   # how deep the phone folder is searched (some importers make a folder per month)
DAY_STARTS_AT = timedelta(hours=4)   # a night out counts with the day it began
LIVE_CLIP_S = 5.0               # the movie of a Live Photo is about 3 s...
LIVE_APART_S = 60               # ...and taken with its photo
_SAMPLE = 64 << 10
_MOOV_MAX = 64 << 20
JPEG_QUALITY = 95
WORKERS = 4
SPARE_BYTES = 200 << 20
UNCOMPRESSED = {".bmp", ".tiff"}   # always the same size, and often alike in places
_CHUNK = 4 << 20
_MP4_EPOCH = 2082844800         # seconds from 1904 (QuickTime) to 1970


class PhoneImportError(ValueError):
    """Nothing can be looked at or added; the text says why, for the person using the app."""


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- ledger

class Ledger:
    """What was added already: ``{"version": 1, "files": {"<bytes>|<fingerprint>": "<when>"}}``. Not by name or
    date: a tidy-up changes those, phones and recorders use names again, and WAVs are often the same size."""

    _lock = threading.Lock()

    def __init__(self, path):
        self.path = Path(path)
        self.files = self._read()

    def _read(self, strict: bool = False) -> dict:
        """``strict``: a file that is there but locked raises, so it is never written over as if it were empty."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return dict(data["files"])
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError) as e:
            if strict and isinstance(e, OSError):
                raise
            logger.warning(f"{self.path} cannot be read ({e}); everything counts as new")
            return {}

    def __contains__(self, key) -> bool:
        return key in self.files

    def add(self, keys) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            self.files = {**self._read(strict=True), **{k: now for k in keys}}
            tmp = self.path.with_name(f".{self.path.name}.tmp{os.getpid()}")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"version": 1, "files": self.files}, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)


# ---------------------------------------------------------------- reading files

def _local_time(stamp: float) -> datetime:
    """Local time of a file date. Windows refuses ones before 1970, which some importers and cards leave."""
    try:
        return datetime.fromtimestamp(stamp)
    except (OSError, OverflowError, ValueError):
        try:
            return datetime(1970, 1, 1) + timedelta(seconds=stamp)
        except OverflowError:
            return datetime(1970, 1, 1)


def heic_available() -> bool:
    try:
        import pillow_heif  # noqa: F401
        return True
    except Exception:  # noqa: BLE001 - a broken build counts as missing
        return False


def _sniff(path: Path) -> str:
    """'jpeg', 'heic' or '' from the first bytes (iPhones and importers mislabel some files)."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
    except OSError:
        return ""
    if head[:2] == b"\xff\xd8":
        return "jpeg"
    if head[4:8] == b"ftyp" and head[8:12] in _HEIC_BRANDS:
        return "heic"
    return ""


def _exif_date(raw) -> datetime | None:
    from PIL import Image
    try:
        if isinstance(raw, bytes):
            exif = Image.Exif()
            exif.load(raw)
        else:
            exif = raw
        ifd = exif.get_ifd(0x8769)
        text = str(ifd.get(36867) or ifd.get(36868) or "").strip("\x00 ")
        return datetime.strptime(text[:19], "%Y:%m:%d %H:%M:%S")
    except Exception:  # noqa: BLE001 - no date, or a damaged block: the file's own date is used
        return None


def _boxes(f, pos: int, end: int):
    """``(kind, start of the contents, end)`` of the boxes in a stretch of an MP4 / MOV file."""
    while pos + 8 <= end:
        f.seek(pos)
        size, kind = struct.unpack(">I4s", f.read(8))
        head = 8
        if size == 1:
            size, head = struct.unpack(">Q", f.read(8))[0], 16
        elif size == 0:
            size = end - pos
        if size < head:
            return
        yield kind, pos + head, min(end, pos + size)
        pos += size


# The iPhone's own date: the clock on the wall where it was filmed, with its time zone.
_CREATION_DATE = re.compile(rb"data\x00\x00\x00\x01.{4}(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)[+-]\d\d:?\d\d", re.S)


def _movie_header(path: Path):
    """``(recorded, seconds)`` from an MP4 / MOV / M4A header, None where unknown. The date is local time where it
    was recorded when the file says so (``com.apple.quicktime.creationdate``, as photos have it), else the
    header's UTC time in this computer's time zone. A file that cannot be opened raises OSError."""
    when = seconds = None
    try:
        with open(path, "rb") as f:
            for kind, start, end in _boxes(f, 0, os.fstat(f.fileno()).st_size):
                if kind != b"moov":
                    continue
                for inner, at, _ in _boxes(f, start, end):
                    if inner != b"mvhd":
                        continue
                    f.seek(at)
                    if f.read(4)[0] == 1:
                        made, _, scale, length = struct.unpack(">QQIQ", f.read(28))
                    else:
                        made, _, scale, length = struct.unpack(">IIII", f.read(16))
                    seconds = length / scale if scale else None
                    if made > _MP4_EPOCH:
                        when = _local_time(made - _MP4_EPOCH)
                    break
                if end - start <= _MOOV_MAX:
                    f.seek(start)
                    moov = f.read(end - start)
                    said = b"com.apple.quicktime.creationdate" in moov and _CREATION_DATE.search(moov)
                    if said:
                        when = datetime.fromisoformat(said[1].decode())
                break
    except (struct.error, ValueError, OverflowError, IndexError):
        pass
    return when, seconds


def _fold(name: str) -> str:
    """Two names a Mac or Windows disk takes for the same file fold to the same text."""
    return unicodedata.normalize("NFC", name).casefold()


def _fingerprint(path: Path, size: int, whole: bool) -> str:
    """Of the start, middle and end of the file: enough to tell photos and clips apart without reading long
    clips. ``whole`` reads all of it: recordings can be silent in all three places."""
    crc = 0
    with open(path, "rb") as f:
        if whole:
            while chunk := f.read(_CHUNK):
                crc = zlib.crc32(chunk, crc)
            return f"{size}|{crc:08x}"
        for at in sorted({0, max(0, size // 2 - _SAMPLE // 2), max(0, size - _SAMPLE)}):
            f.seek(at)
            crc = zlib.crc32(f.read(_SAMPLE), crc)
    return f"{size}|{crc:08x}"


class _Item:
    __slots__ = ("path", "name", "size", "mtime", "kind", "heic", "seconds", "when", "key")

    def __init__(self, path: Path, st, kind: str):
        self.path, self.name, self.size, self.mtime, self.kind = path, path.name, st.st_size, st.st_mtime, kind
        self.key = None         # set by _read_key
        self.heic = kind == "photo" and path.suffix.lower() in HEIC_EXTENSIONS
        self.seconds = None
        self.when = _local_time(st.st_mtime)

    @property
    def day(self) -> str:
        return (self.when - DAY_STARTS_AT).date().isoformat()


_details: dict = {}     # (path, size, mtime) -> (when, heic, seconds): a second look is quick
_keys: dict = {}        # the same -> ledger key


def _read_key(item: _Item) -> None:
    at = (str(item.path), item.size, item.mtime)
    if at not in _keys:
        try:
            _keys[at] = _fingerprint(item.path, item.size,
                                      item.kind == "voice" or item.path.suffix.lower() in UNCOMPRESSED)
        except OSError:
            item.key = f"{item.size}|unreadable|{item.name}"     # new until it can be read
            return
    item.key = _keys[at]


def _read_details(item: _Item) -> None:
    key = (str(item.path), item.size, item.mtime)
    found = _details.get(key)
    if found is None:
        when, seconds, heic, read = None, None, False, True
        if item.kind == "photo":
            sniffed = _sniff(item.path)
            heic = sniffed == "heic" or (item.heic and sniffed != "jpeg")
            try:
                if heic:
                    import pillow_heif
                    when = _exif_date(pillow_heif.open_heif(item.path).info.get("exif") or b"")
                else:
                    from PIL import Image
                    with Image.open(item.path) as im:
                        when = _exif_date(im.getexif())
            except Exception:  # noqa: BLE001 - unreadable or no HEIC reader: reported when it is added
                read = False
        else:
            try:
                when, seconds = _movie_header(item.path)
            except OSError:
                read = False
        # A camera whose clock was never set says 1970 / 2000-something in the future: use the file's date.
        if when and not (datetime(1995, 1, 1) < when < datetime.now() + timedelta(days=2)):
            when = None
        found = (when, heic, seconds)
        if read:    # else look again next time: it may be locked now, or the HEIC reader not installed yet
            _details[key] = found
    when, item.heic, item.seconds = found
    if when:
        item.when = when


# ---------------------------------------------------------------- looking

def check_phone_folder(folder, workdir=None) -> Path:
    """The folder, resolved, or PhoneImportError with the reason it cannot be used."""
    path = Path(folder).expanduser().resolve()
    if any(p.suffix.lower() == ".photoslibrary" for p in (path, *path.parents)):
        raise PhoneImportError("That is inside the Photos library. Import into an ordinary folder and choose that.")
    if not path.is_dir():
        raise PhoneImportError(f"The phone folder is missing: {path}")
    if workdir is not None and path.is_relative_to(respell(Path(workdir).resolve(), path)):
        raise PhoneImportError("The phone folder is inside the working directory. Choose a folder outside it.")
    return path


def default_voice_folder(workdir) -> Path:
    return Path(workdir) / VOICE_FOLDER_NAME


def _walk(root: Path, skip: set, depth: int = 0):
    try:
        entries = sorted(os.scandir(root), key=lambda e: e.name)
    except OSError as e:
        if depth == 0:
            raise PhoneImportError(f"Cannot look in {root}: {e.strerror or e}") from e
        return
    for e in entries:
        if e.name.startswith("."):
            continue
        try:
            if e.is_symlink():
                continue
            if e.is_dir():
                p = Path(e.path)
                if (depth < MAX_DEPTH and p.resolve() not in skip and p.suffix.lower() != ".photoslibrary"
                        and not e.name.lower().endswith("_aligned") and not (p / PROJECT_FILE).exists()):
                    yield from _walk(p, skip, depth + 1)
            elif e.is_file():
                yield Path(e.path), os.stat(e.path)
        except OSError:
            continue


def _phone_zip(path: Path):
    """``{name, media}`` for a zip the phone app made, else None."""
    try:
        with open_archive(path) as zf:
            name = archive_name(path)
            base, members, _ = _archive_members(zf, Path(name).stem, name)
            focal = next((i for i, n in members if n == "focal_points.json"), None)
            media = sum(1 for _, n in members if n not in ARCHIVE_STATE_FILES)
            if focal is None or not media or focal.file_size > 50 << 20:
                return None
            data = json.loads(zf.read(focal).decode("utf-8"))
            if data["_meta"]["made_on"] != "phone":
                return None
            crcs = repr(sorted((i.filename, i.CRC) for i in zf.infolist()))
            return {"name": _archive_set_name(base), "media": media, "key": f"zip|{zlib.crc32(crcs.encode()):08x}"}
    except OSError:     # locked: the caller asks again
        raise
    except Exception:  # noqa: BLE001 - someone else's zip, or one still arriving
        return None


def _zip_info(path: Path, size: int, mtime: float):
    key = (str(path), size, mtime)
    if key not in _details:
        try:
            _details[key] = _phone_zip(path)
        except OSError:
            return None
    return _details[key]


def _pair(item: _Item):
    return item.path.parent, _fold(item.path.stem)


def _taken_together(photo: _Item, clip: _Item) -> bool:
    """Whether a short clip belongs to the photo of the same name: names come round again after IMG_9999 or on
    a new phone, so the times must agree too, give or take a time zone (some clips only carry UTC)."""
    _read_details(photo)
    if photo.heic and not heic_available():
        return True     # its date cannot be read yet
    apart = abs((photo.when - clip.when).total_seconds())
    off = apart % 900
    return apart <= 14 * 3600 + LIVE_APART_S and min(off, 900 - off) <= LIVE_APART_S


def zip_key(path) -> str | None:
    """The ledger key of a phone app zip (its contents: the same set sent again after a change is new)."""
    try:
        info = _phone_zip(Path(path))
    except OSError:
        return None
    return info and info["key"]


def _collect(phone_folder, workdir, voice_folder, downloads, ledger: Ledger, everything: bool):
    """``(items by day, zips, notes)``: what is new (or everything) in both places."""
    items, zips, seen = [], [], set()
    split = set()       # the first parts of zips in parts, each looked at once
    away = set()        # the same of photos that are only online: their movie waits for them
    photos: dict = {}   # (folder, stem) -> every photo there, new or not: a Live Photo's movie sits beside it
    notes = {"already": 0, "online_only": 0, "unreadable": {}, "problems": []}

    def add_zip(path, st):
        first = archive_first(path)
        files = [(path, st)]
        if archive_name(path) != path.name:     # one of the parts of a large set: they count as one zip
            if first in split:
                return
            split.add(first)
            files = [(p, os.stat(p)) for p in archive_files(first)]
        if any(is_online_only(p, s) for p, s in files):
            return
        path, size, at = first, sum(s.st_size for _, s in files), max((s.st_mtime for _, s in files), default=0)
        info = _zip_info(path, size, at) if files else None
        if info is None and _SENT_IN_PARTS.search(path.name):
            notes["problems"].append(f"{archive_name(path)} is not complete yet: "
                                     f"{len(files)} part{'s are' if len(files) != 1 else ' is'} here. "
                                     "Send the others from the phone too.")
        if info is None or info["key"] in seen:
            return
        key = info["key"]
        seen.add(key)
        if key in ledger and not everything:
            notes["already"] += 1
            return
        day = (_local_time(at) - DAY_STARTS_AT).date().isoformat()
        zips.append({"path": str(path), "bytes": size, "day": day, "at": at, **info})

    if phone_folder:
        try:
            root = check_phone_folder(phone_folder, workdir)
            skip = {Path(p).resolve() for p in (workdir, voice_folder) if p}
            for path, st in _walk(root, skip):
                ext = path.suffix.lower()
                if ext == ".zip" or archive_name(path) != path.name:
                    add_zip(path, st)
                    continue
                if ext in IMAGE_EXTENSIONS or ext in HEIC_EXTENSIONS:
                    kind = "photo"
                elif ext in VIDEO_EXTENSIONS:
                    kind = "clip"
                elif ext in VOICE_EXTENSIONS:
                    kind = "voice"
                else:
                    if ext and ext not in SILENT_EXTENSIONS:
                        notes["unreadable"][ext] = notes["unreadable"].get(ext, 0) + 1
                    continue
                if is_online_only(path, st):
                    notes["online_only"] += 1
                    if kind == "photo":
                        away.add((path.parent, _fold(path.stem)))
                    continue
                items.append(_Item(path, st, kind))
                if kind == "photo":
                    photos.setdefault(_pair(items[-1]), []).append(items[-1])
        except PhoneImportError as e:
            notes["problems"].append(str(e))
    if downloads:
        try:
            with os.scandir(downloads) as entries:
                for e in entries:
                    if archive_name(e.path).lower().endswith(".zip") and not e.name.startswith(".") and e.is_file():
                        add_zip(Path(e.path), os.stat(e.path))
        except FileNotFoundError:
            pass
        except OSError as e:
            notes["problems"].append(f"Cannot look in Downloads ({e.strerror or e}).")

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(_read_key, items))
        if not everything:
            new = [i for i in items if i.key not in ledger]
            notes["already"] += len(items) - len(new)
            items = new
        once: dict = {}     # the same file twice in the phone folder (imported again) is one: the oldest copy
        for i in sorted(items, key=lambda i: i.mtime):
            once.setdefault((i.kind, i.key), i)
        items = list(once.values())
        list(pool.map(_read_details, items))
    for i in items:
        if i.kind != "clip" or i.path.suffix.lower() != ".mov" or i.seconds is None or i.seconds > LIVE_CLIP_S:
            continue
        photo = next((p for p in photos.get(_pair(i), ()) if _taken_together(p, i)), None)
        if photo:
            i.kind, i.when = "live", photo.when     # the same day as its photo, whatever its own clock says
        elif _pair(i) in away:
            i.kind = "live"
            notes["online_only"] += 1
    # Its photo was added before: nothing to offer.
    new_photos = {_pair(i) for i in items if i.kind == "photo"}
    items = [i for i in items if i.kind != "live" or _pair(i) in new_photos]
    days: dict = {}
    for i in sorted(items, key=lambda i: (i.when, i.name.lower())):
        days.setdefault(i.day, []).append(i)
    zips.sort(key=lambda z: -z["at"])
    return days, zips, notes


def scan(phone_folder, workdir, voice_folder, downloads, ledger: Ledger, everything: bool = False) -> dict:
    """What **Add from phone** offers, newest day first."""
    days, zips, notes = _collect(phone_folder, workdir, voice_folder, downloads, ledger, everything)
    out = []
    for day, items in sorted(days.items(), reverse=True):
        count = {k: sum(1 for i in items if i.kind == k) for k in ("photo", "clip", "voice", "live")}
        out.append({
            "day": day, "photos": count["photo"], "clips": count["clip"], "voice": count["voice"],
            "live": count["live"], "heic": sum(1 for i in items if i.heic),
            "bytes": sum(i.size for i in items if i.kind != "live"),
        })
    return {
        "days": out,
        "zips": [{k: z[k] for k in ("path", "name", "media", "bytes", "day")} for z in zips],
        "already": notes["already"],
        "online_only": notes["online_only"],
        "unreadable": notes["unreadable"],
        "problems": notes["problems"],
        "heic_available": heic_available(),
    }


# ---------------------------------------------------------------- adding

def heic_to_jpeg(src: Path, dest: Path) -> None:
    """The main picture of a HEIC file as an upright 8-bit sRGB JPEG with its EXIF."""
    import pillow_heif
    from PIL import Image, ImageCms

    im = pillow_heif.open_heif(src).to_pillow()    # rotation applied, EXIF orientation reset
    exif, icc = im.info.get("exif"), im.info.get("icc_profile")
    if im.mode != "RGB":
        im = im.convert("RGB")
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
    if icc:     # iPhone photos are Display P3; the Aligner and Montage read plain RGB
        try:
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(BytesIO(icc)), srgb, outputMode="RGB")
        except (ImageCms.PyCMSError, OSError) as e:     # OSError: a damaged profile
            logger.warning(f"{src.name}: colour profile not converted ({e})")
    im = Image.frombytes("RGB", im.size, im.tobytes())     # nothing else from the HEIC comes along
    options = {"quality": JPEG_QUALITY, "subsampling": 0, "icc_profile": srgb.tobytes()}
    try:
        im.save(dest, "JPEG", exif=exif or b"", **options)
    except (ValueError, OSError):   # an EXIF block too big for a JPEG
        im.save(dest, "JPEG", **options)


def _free_name(name: str, taken: set) -> str:
    """``name``, or ``name-2.ext``… when it is taken (case ignored); marks it taken."""
    name = _UNSAFE_NAME.sub("_", name)
    stem, ext = os.path.splitext(name)
    n, out = 2, name
    while _fold(out) in taken:
        out = f"{stem}-{n}{ext}"
        n += 1
    taken.add(_fold(out))
    return out


class _Run:
    """Progress in bytes and Cancel, shared by the copies and conversions of one run."""

    def __init__(self, total: int, progress, cancelled):
        self.total, self.done = total, 0
        self._progress, self._cancelled, self._lock = progress, cancelled, threading.Lock()

    def check(self):
        if self._cancelled and self._cancelled():
            raise Cancelled()

    def step(self, n: int, label: str):
        with self._lock:
            self.done += n
            if self._progress:
                self._progress(self.done, self.total, label)

    def copy(self, item: _Item, dest: Path):
        copied = 0
        with open(item.path, "rb") as src, open(dest, "xb") as out:
            while chunk := src.read(_CHUNK):
                self.check()
                out.write(chunk)
                copied += len(chunk)
                self.step(len(chunk), item.name)
        self.unchanged(item, copied)
        self.date(item, dest)   # not its flags: a read-only copy could not be tidied away

    @staticmethod
    def unchanged(item: _Item, copied: int):
        """Windows gives a file its full size before its contents are there, so its date counts as well."""
        st = os.stat(item.path)
        if copied != item.size or (st.st_size, st.st_mtime) != (item.size, item.mtime):
            raise OSError("it is still being copied; look again in a moment")

    @staticmethod
    def date(item: _Item, dest: Path):
        stamp = max(item.mtime, 0)      # an earlier date cannot be sent to the browser on Windows
        os.utime(dest, (stamp, stamp))

    def convert(self, item: _Item, dest: Path):
        self.check()
        heic_to_jpeg(item.path, dest)
        self.unchanged(item, item.size)
        self.date(item, dest)
        self.step(item.size, item.name)


def _reason(e: Exception) -> str:
    return (e.strerror if isinstance(e, OSError) and e.strerror else str(e)) or e.__class__.__name__


def _write_pictures(items, folder: Path, run: _Run, failed: list) -> list:
    """Copy / convert into ``folder``; returns ``[(item, name)]`` in the order they were taken."""
    can_heic = heic_available()
    jobs, taken = [], set()
    for i in items:
        if i.heic and not can_heic:
            failed.append(f"{i.name}: HEIC photos need the pillow-heif package (Help, Check setup)")
            run.step(i.size, i.name)
            continue
        name = i.path.stem + (".jpg" if i.heic or i.path.suffix.lower() in HEIC_EXTENSIONS else i.path.suffix)
        jobs.append((i, _free_name(name, taken)))

    def one(job):
        item, name = job
        dest = folder / name
        try:
            run.convert(item, dest) if item.heic else run.copy(item, dest)
            return job
        except Cancelled:
            raise
        except FileExistsError:     # another file's copy: leave it alone
            failed.append(f"{item.name}: a file of that name is already in the set")
            return None
        except Exception as e:  # noqa: BLE001 - one bad file never stops the rest
            dest.unlink(missing_ok=True)
            failed.append(f"{item.name}: {_reason(e)}")
            return None

    with ThreadPoolExecutor(WORKERS) as pool:
        futures = [pool.submit(one, j) for j in jobs]
        try:
            return [r for r in (f.result() for f in futures) if r]
        except Cancelled:
            pool.shutdown(wait=True, cancel_futures=True)
            raise


_DATED = re.compile(r"^\d{4}-\d\d-\d\d")


def _already_there(item: _Item, name: str, there: dict) -> bool:
    """Whether this very recording is in the voice folder, as ``name`` or ``name-2``…"""
    stem, ext = os.path.splitext(_UNSAFE_NAME.sub("_", name))
    n, path = 2, there.get(_fold(stem + ext))
    while path is not None:
        try:
            if filecmp.cmp(item.path, path, shallow=False):
                return True
        except OSError:
            pass
        n, path = n + 1, there.get(_fold(f"{stem}-{n}{ext}"))
    return False


def _write_voice(items, folder: Path, run: _Run, failed: list) -> list:
    """Copy voice recordings into the voice folder, their day in front. Returns the items that are there."""
    if not items:
        return []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        there_now = {_fold(p.name): p for p in folder.iterdir()}
    except OSError as e:
        failed.append(f"Voice recordings: cannot write to {folder} ({_reason(e)})")
        return []
    there = []
    for i in items:
        name = i.name if _DATED.match(i.name) else f"{i.day} {i.name}"
        if _already_there(i, name, there_now):
            there.append(i)     # added before
            run.step(i.size, i.name)
            continue
        dest = folder / _free_name(name, set(there_now))
        tmp = folder / f".fpa-{os.getpid()}-{dest.name}"
        try:
            tmp.unlink(missing_ok=True)
            run.copy(i, tmp)
            if dest.exists():
                raise OSError("a file of that name just appeared in the voice folder")
            rename_when_free(tmp, dest)
            there_now[_fold(dest.name)] = dest
            there.append(i)
        except Cancelled:
            tmp.unlink(missing_ok=True)
            raise
        except OSError as e:
            tmp.unlink(missing_ok=True)
            failed.append(f"{i.name}: {_reason(e)}")
    return there


def _size_text(n: int) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{max(1, round(n / 1e6))} MB"


def add(project: Project, days, zips, *, phone_folder, voice_folder, downloads, ledger: Ledger,
        everything: bool = False, progress=None, cancelled=None) -> dict:
    """Add the chosen days (``YYYY-MM-DD``) and zips (paths). Each day's photos and clips become a set named
    after it, in the order they were taken; its voice recordings go to ``voice_folder``. A file (or a day) that
    fails is reported in ``failed`` and stays new. ``cancelled()`` is asked between chunks: the day it stops in leaves no set, days
    finished before it stay.

    Returns ``{added: [set names], photos, clips, converted, live, voice, voice_folder, failed, cancelled}``.
    """
    voice_folder = Path(voice_folder)
    report = {"added": [], "photos": 0, "clips": 0, "converted": 0, "live": 0, "voice": 0,
              "voice_folder": str(voice_folder), "zip_media": 0, "skipped": [], "failed": [], "cancelled": False}
    found, _, notes = ({}, [], {"problems": []}) if not days else _collect(
        phone_folder, project.workdir, voice_folder, None, ledger, everything)
    chosen = [(d, found[d]) for d in sorted(set(days)) if d in found]
    if days and not chosen:
        raise PhoneImportError(" ".join(notes["problems"]) or "Those files are no longer in the phone folder.")
    zip_paths = [Path(z) for z in zips]
    zip_sizes = {z: sum(p.stat().st_size for p in archive_files(z)) for z in zip_paths if z.is_file()}
    total = sum(i.size for _, items in chosen for i in items if i.kind != "live") + sum(zip_sizes.values())
    # A JPEG at this quality is up to about five times its HEIC.
    need = total + 4 * sum(i.size for _, items in chosen for i in items if i.heic)
    free = shutil.disk_usage(project.workdir).free
    if need + SPARE_BYTES > free:
        raise PhoneImportError(f"Not enough room for this: it needs about {_size_text(need)}, "
                               f"{_size_text(free)} is free.")
    run = _Run(total, progress, cancelled)
    failed = report["failed"]

    def remember(items, keys=()):
        for i in items:
            if "|unreadable|" in i.key:     # locked when it was looked at, but it could be copied
                _read_key(i)
        try:
            ledger.add([*keys, *(i.key for i in items if "|unreadable|" not in i.key)])
        except OSError as e:
            text = f"the list of what was added ({_reason(e)}), so it will be offered again"
            if text not in failed:
                failed.append(text)

    def add_day(day, items):
        pictures = [i for i in items if i.kind in ("photo", "clip")]
        if pictures:
            written: list = []

            def write(folder: Path):
                written[:] = _write_pictures(pictures, folder, run, failed)
                return [name for _, name in written]

            name = project.create_set(day, write)
            if name:
                report["added"].append(name)
                report["photos"] += sum(1 for i, _ in written if i.kind == "photo")
                report["clips"] += sum(1 for i, _ in written if i.kind == "clip")
                report["converted"] += sum(1 for i, _ in written if i.heic)
                # Live Photos' movies go with their photo; ones whose photo failed stay new.
                done = {_pair(i) for i, _ in written}
                live = [i for i in items if i.kind == "live" and _pair(i) in done]
                report["live"] += len(live)
                remember([i for i, _ in written] + live)
        # One at a time, so Stop keeps count of the recordings already in the folder.
        for i in (i for i in items if i.kind == "voice"):
            if _write_voice([i], voice_folder, run, failed):
                report["voice"] += 1
                remember([i])

    try:
        for day, items in chosen:
            try:
                add_day(day, items)
            except Cancelled:
                raise
            except Exception as e:  # noqa: BLE001 - the days before it are there: say so, and go on
                logger.exception(f"Adding {day} failed")
                failed.append(f"{day}: {_reason(e)}")
        for path in zip_paths:
            run.check()
            info: dict = {}
            key = zip_key(path)
            left = zip_sizes.get(path, 0)

            def step(n):
                nonlocal left
                run.check()
                n = min(n, left)    # a compressed zip holds more than its size
                left -= n
                run.step(n, archive_name(path))

            try:
                report["added"].append(project.import_archive(path, report=info, step=step))
            except (ValueError, OSError) as e:
                failed.append(str(e))
            else:
                report["zip_media"] += info.get("media", 0)
                report["skipped"] += info.get("skipped", [])
                if key:
                    remember([], [key])
            run.step(left, archive_name(path))
    except Cancelled:
        report["cancelled"] = True
    return report
