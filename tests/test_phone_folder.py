"""Add from phone by cable: new photos, clips and voice recordings in the phone folder, by day; HEIC to JPEG;
sets from the phone app found in Downloads; what was added is offered once. All files are made up here."""

from __future__ import annotations

import io
import json
import os
import shutil
import struct
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageCms, ImageOps

import phone_import as pi
from aligner_core import FocalPointAlignerCore
from project import Project

pillow_heif = pytest.importorskip("pillow_heif")

DAY1, DAY2 = "2026-12-24", "2026-12-26"


def _exif(when: str, orientation=None) -> bytes:
    exif = Image.Exif()
    if orientation:
        exif[274] = orientation
    exif.get_ifd(0x8769)[36867] = when
    return exif.tobytes()


def photo(path: Path, when="2026:12:26 12:00:00", color=(200, 40, 40), size=(80, 60)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, "JPEG", exif=_exif(when))
    return path


def heic(path: Path, when="2026:12:26 12:00:00", im=None, **save) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = im or Image.new("RGB", (96, 64), (40, 160, 60))
    pillow_heif.from_pillow(im).save(path, exif=_exif(when), quality=95, **save)
    return path


def movie(path: Path, when: str, seconds: float, extra=b"", local=None) -> Path:
    """An MP4-like file with only a header (what the scan reads): the date in UTC and the length."""
    path.parent.mkdir(parents=True, exist_ok=True)
    made = int(datetime.fromisoformat(when).timestamp()) + pi._MP4_EPOCH
    mvhd = struct.pack(">I4sIIIII", 28, b"mvhd", 0, made, made, 600, int(seconds * 600))
    body = struct.pack(">I4s", 16, b"ftyp") + b"qt  \0\0\0\0" + struct.pack(">I4s", 12 + len(extra), b"mdat") + b"data" + extra
    if local:   # what the iPhone writes beside it
        mvhd += b"keys com.apple.quicktime.creationdate ilst data" + b"\0\0\0\1" + b"\0" * 4 + local.encode()
    path.write_bytes(body + struct.pack(">I4s", 8 + len(mvhd), b"moov") + mvhd)
    return path


def phone_zip(path: Path, name="Kanal", made_on="phone") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (9, 90, 200)).save(buf, "JPEG")
    meta = {"version": "2.0", **({"made_on": made_on} if made_on else {})}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{name}/a.jpg", buf.getvalue())
        z.writestr(f"{name}/focal_points.json", json.dumps({"_meta": meta, "order": ["a.jpg"]}))
    return path


class Place:
    def __init__(self, tmp: Path):
        self.phone = tmp / "phone"
        self.downloads = tmp / "Downloads"
        self.phone.mkdir()
        self.downloads.mkdir()
        self.project = Project(tmp / "work")
        self.voice = pi.default_voice_folder(self.project.workdir)
        self.ledger_path = tmp / "prefs" / "phone_imports.json"

    @property
    def ledger(self):
        return pi.Ledger(self.ledger_path)

    def scan(self, **kw):
        return pi.scan(self.phone, self.project.workdir, self.voice, self.downloads, self.ledger, **kw)

    def add(self, days=(), zips=(), **kw):
        return pi.add(self.project, days, zips, phone_folder=self.phone, voice_folder=self.voice,
                      downloads=self.downloads, ledger=self.ledger, **kw)


@pytest.fixture
def place(tmp_path):
    return Place(tmp_path)


def _names(folder: Path):
    return sorted(p.name for p in folder.iterdir())


def _hidden(place):
    return [p.name for p in place.project.workdir.iterdir() if p.name.startswith(pi.Path(".fpa-import-").name)]


def test_a_day_becomes_a_set_in_the_order_it_was_taken(place):
    # File names in another order than the times; a camera's file between two from the phone.
    photo(place.phone / "IMG_0003.JPG", "2026:12:26 10:00:00")
    photo(place.phone / "DSC01.jpg", "2026:12:26 11:00:00", (1, 2, 200))
    heic(place.phone / "IMG_0001.HEIC", "2026:12:26 12:30:00")
    movie(place.phone / "Süßer Brunnen 4.m4a", "2026-12-26T13:00:00", 40)
    photo(place.phone / "IMG_0000.JPG", "2026:12:24 09:00:00")
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in place.phone.iterdir()}

    found = place.scan()
    assert [d["day"] for d in found["days"]] == [DAY2, DAY1], "newest first"
    d = found["days"][0]
    assert (d["photos"], d["clips"], d["voice"], d["heic"], d["live"]) == (3, 0, 1, 1, 0)

    r = place.add([DAY2])
    assert r["added"] == [DAY2] and r["failed"] == [] and not r["cancelled"]
    assert (r["photos"], r["converted"], r["voice"]) == (3, 1, 1)
    folder = place.project.workdir / DAY2
    assert _names(folder) == ["DSC01.jpg", "IMG_0001.jpg", "IMG_0003.JPG"]
    assert _names(place.voice) == [f"{DAY2} Süßer Brunnen 4.m4a"]

    core = FocalPointAlignerCore(place.project.core_config(DAY2, 40, 30))
    order = ["IMG_0003.JPG", "DSC01.jpg", "IMG_0001.jpg"]
    assert [f.name for f in core.image_files] == order
    assert core.arrangements["original"] == order
    core.save_focal_points()

    # The phone folder is only read, and what was added is not offered again; the other day still is.
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in place.phone.iterdir()} == before
    again = place.scan()
    assert [d["day"] for d in again["days"]] == [DAY1] and again["already"] == 4
    assert [d["day"] for d in place.scan(everything=True)["days"]] == [DAY2, DAY1]
    assert _hidden(place) == []
    # Voice recordings are not a set.
    assert [s["name"] for s in place.project.list_sets()] == [DAY2]


def test_written_state_is_a_valid_focal_points_json(place):
    from tests.test_contracts import CC
    photo(place.phone / "a.jpg")
    place.add([DAY2])
    assert CC.validate("fpa.focal", str(place.project.state_dir(DAY2) / "focal_points.json"), strict=True) == []


def test_more_of_the_same_day_makes_a_second_set(place):
    photo(place.phone / "a.jpg")
    assert place.add([DAY2])["added"] == [DAY2]
    photo(place.phone / "b.jpg", color=(3, 3, 3), size=(50, 50))
    assert place.add([DAY2])["added"] == [f"{DAY2}-2"]
    assert _names(place.project.workdir / f"{DAY2}-2") == ["b.jpg"]


def test_a_night_counts_with_the_day_it_began(place):
    photo(place.phone / "late.jpg", "2026:12:27 03:30:00")
    photo(place.phone / "early.jpg", "2026:12:27 05:00:00", (1, 1, 1))
    assert [d["day"] for d in place.scan()["days"]] == ["2026-12-27", DAY2]


@pytest.mark.parametrize("turn", range(1, 9))
def test_heic_is_upright_srgb_and_keeps_its_date(place, turn):
    # Four corners; stored as the sensor saw them with the turn beside them, as an iPhone does.
    a = np.zeros((64, 96, 3), np.uint8)
    a[:32, :48], a[:32, 48:], a[32:, :48], a[32:, 48:] = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)
    src = place.phone / "IMG_1.HEIC"
    exif = _exif("2026:12:26 12:00:00", orientation=turn)
    pillow_heif.from_pillow(Image.fromarray(a)).save(src, quality=95, exif=exif)
    im = Image.fromarray(a)
    im.getexif()[274] = turn
    want = np.asarray(ImageOps.exif_transpose(im)).astype(int)
    dest = place.phone.parent / "out.jpg"
    pi.heic_to_jpeg(src, dest)
    with Image.open(dest) as out:
        assert out.format == "JPEG" and out.mode == "RGB"
        assert out.getexif().get(274, 1) == 1, "not turned twice"
        assert out.getexif().get_ifd(0x8769)[36867] == "2026:12:26 12:00:00"
        got = np.asarray(out).astype(int)
        assert got.shape == want.shape and np.abs(got - want).mean() < 6
        assert "sRGB" in ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(out.info["icc_profile"])))


def _display_p3() -> bytes:
    """An sRGB profile with Display P3's primaries put in (same tone curve, as Apple's profile has)."""
    raw = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    primaries = {b"rXYZ": (0.51512, 0.2412, -0.00105), b"gXYZ": (0.29198, 0.69225, 0.04189),
                 b"bXYZ": (0.1571, 0.06657, 0.78407)}
    for n in range(struct.unpack_from(">I", raw, 128)[0]):
        tag, at, _ = struct.unpack_from(">4sII", raw, 132 + 12 * n)
        if tag in primaries:
            struct.pack_into(">3i", raw, at + 8, *(round(v * 65536) for v in primaries[tag]))
    return bytes(raw)


def test_heic_display_p3_becomes_srgb(place):
    im = Image.new("RGB", (64, 64), (200, 100, 100))
    im.info["icc_profile"] = _display_p3()
    src = place.phone / "p3.heic"
    pillow_heif.from_pillow(im).save(src, quality=95)
    out = place.phone.parent / "p3.jpg"
    pi.heic_to_jpeg(src, out)
    with Image.open(out) as got:
        r, g, b = got.getpixel((32, 32))
    # The same colour needs more red and less green in sRGB: (213, 95, 97) by the matrices.
    assert abs(r - 213) <= 4 and abs(g - 95) <= 4 and abs(b - 97) <= 4, (r, g, b)


def test_mislabelled_files(place):
    heic(place.phone / "really_heic.JPG")
    photo(place.phone / "really_jpeg.HEIC", color=(7, 7, 7))
    r = place.add([DAY2])
    assert r["failed"] == [] and r["converted"] == 1
    for p in (place.project.workdir / DAY2).iterdir():
        with Image.open(p) as im:
            assert im.format == "JPEG", p.name


def test_a_converted_name_that_is_taken(place):
    photo(place.phone / "IMG_0001.jpg", "2026:12:26 08:00:00")
    heic(place.phone / "IMG_0001.HEIC", "2026:12:26 09:00:00")
    (place.phone / "202612").mkdir()
    photo(place.phone / "202612" / "img_0001.JPG", "2026:12:26 10:00:00", (5, 5, 5), (30, 30))
    place.add([DAY2])
    assert _names(place.project.workdir / DAY2) == ["IMG_0001-2.jpg", "IMG_0001.jpg", "img_0001-3.JPG"]


def test_live_photo_movies_are_left_out_and_counted(place):
    heic(place.phone / "IMG_0010.HEIC")
    movie(place.phone / "IMG_0010.MOV", "2026-12-26T12:00:00", 2.6)
    movie(place.phone / "IMG_0011.MOV", "2026-12-26T12:01:00", 2.0, b"x")    # a short clip of its own
    photo(place.phone / "IMG_0012.JPG", color=(8, 8, 8))
    movie(place.phone / "IMG_0012.MOV", "2026-12-26T12:02:00", 30, b"yy")    # long: not a Live Photo's movie
    d = place.scan()["days"][0]
    assert (d["photos"], d["clips"], d["live"]) == (2, 2, 1)
    r = place.add([DAY2])
    assert r["live"] == 1
    assert _names(place.project.workdir / DAY2) == ["IMG_0010.jpg", "IMG_0011.MOV", "IMG_0012.JPG", "IMG_0012.MOV"]
    assert place.scan()["days"] == []
    # The movie turns up only later (or again, another size): still not a clip of its own.
    movie(place.phone / "IMG_0010.MOV", "2026-12-26T12:00:00", 2.6, b"other size")
    assert place.scan()["days"] == []


def test_names_that_come_round_again_are_not_live_photos(place):
    photo(place.phone / "IMG_0001.JPG", "2024:05:01 12:00:00")
    place.add(["2024-05-01"])
    movie(place.phone / "IMG_0001.MOV", "2026-12-26T12:00:00", 3)      # a new phone counts from 1 again
    assert place.scan()["days"][0]["clips"] == 1
    assert place.add([DAY2])["clips"] == 1


def test_live_photo_abroad(place):
    # The movie's header is in UTC; here the photo says 09:00 on a wall some whole hours away.
    heic(place.phone / "IMG_0002.HEIC", "2026:12:26 09:00:01")
    movie(place.phone / "IMG_0002.MOV", "2026-12-26T14:00:00", 2.5)
    assert [(d["day"], d["clips"], d["live"]) for d in place.scan()["days"]] == [(DAY2, 0, 1)]


def test_a_live_movie_goes_with_the_day_of_its_photo(place):
    heic(place.phone / "IMG_0003.HEIC", "2026:12:26 23:00:00")
    movie(place.phone / "IMG_0003.MOV", "2026-12-27T09:00:00", 2.5)     # UTC, read ten hours off
    assert [(d["day"], d["photos"], d["live"]) for d in place.scan()["days"]] == [(DAY2, 1, 1)]


def test_the_movie_of_an_online_only_photo_waits(place, monkeypatch):
    heic(place.phone / "IMG_0004.HEIC")
    movie(place.phone / "IMG_0004.MOV", "2026-12-26T12:00:00", 2.5)
    monkeypatch.setattr(pi, "is_online_only", lambda path, st=None: Path(path).suffix == ".HEIC")
    found = place.scan()
    assert found["days"] == [] and found["online_only"] == 2


def test_recordings_that_only_differ_somewhere_quiet(tmp_path):
    a, b = bytearray(1 << 20), bytearray(1 << 20)
    b[200_000] = 1
    for n, raw in (("a.wav", a), ("b.wav", b)):
        (tmp_path / n).write_bytes(raw)
    assert pi._fingerprint(tmp_path / "a.wav", 1 << 20, True) != pi._fingerprint(tmp_path / "b.wav", 1 << 20, True)


def test_clips_keep_the_time_of_the_place_they_were_filmed(place):
    photo(place.phone / "b.jpg", "2026:12:26 12:30:00")
    movie(place.phone / "a.MOV", "2026-12-26T23:05:00", 20, local="2026-12-26T12:05:00-1000")
    movie(place.phone / "c.MOV", "2026-12-26T06:00:00", 20, b"c", local="2026-12-26T12:45:00+0545")
    place.add([DAY2])
    order = json.loads((place.project.state_dir(DAY2) / "focal_points.json").read_text())["order"]
    assert order == ["a.MOV", "b.jpg", "c.MOV"]


def test_names_a_mac_takes_for_one(place):
    import unicodedata
    composed, split = (unicodedata.normalize(f, "Müller.m4a") for f in ("NFC", "NFD"))
    movie(place.phone / "1" / composed, "2026-12-26T12:00:00", 5)
    movie(place.phone / "2" / split, "2026-12-26T13:00:00", 5, b"another")
    assert place.add([DAY2])["voice"] == 2
    assert len({pi._fold(n) for n in _names(place.voice)}) == 2
    taken = set()
    assert pi._fold(pi._free_name(composed, taken)) != pi._fold(pi._free_name(split, taken))


def test_same_name_and_size_is_not_the_same_recording(place):
    for n, byte in ((1, b"\1"), (2, b"\2")):
        p = place.phone / str(n) / "ZOOM0001.WAV"
        p.parent.mkdir()
        p.write_bytes(b"RIFF" + byte * 5000)
        stamp = datetime(2026, 12, 26, 12 + n).timestamp()
        os.utime(p, (stamp, stamp))
        assert place.add([DAY2])["voice"] == 1
    assert {(place.voice / n).read_bytes()[-1] for n in _names(place.voice)} == {1, 2}


def test_a_day_that_fails_does_not_hide_the_others(place, monkeypatch):
    photo(place.phone / "old.jpg", "2026:12:24 12:00:00")
    photo(place.phone / "new.jpg")
    real = place.project.create_set

    def create(day, write):
        if day == DAY1:
            raise OSError(28, "No space left on device")
        return real(day, write)
    monkeypatch.setattr(place.project, "create_set", create)
    r = place.add([DAY1, DAY2])
    assert r["added"] == [DAY2] and r["failed"] == [f"{DAY1}: No space left on device"]


def test_a_ledger_that_cannot_be_written_is_said(place, monkeypatch):
    photo(place.phone / "a.jpg")

    def refuse(self, keys):
        raise OSError(13, "Permission denied")
    monkeypatch.setattr(pi.Ledger, "add", refuse)
    r = place.add([DAY2])
    assert r["added"] == [DAY2] and "offered again" in r["failed"][0]


def test_a_read_only_file_leaves_nothing_behind(place):
    p = photo(place.phone / "a.jpg")
    photo(place.phone / "b.jpg", "2026:12:26 13:00:00")
    os.chmod(p, 0o444)
    stop = []
    r = place.add([DAY2], progress=lambda *a: stop.append(1), cancelled=lambda: bool(stop))
    assert r["cancelled"] and _hidden(place) == []
    os.chmod(p, 0o644)


def test_a_bad_file_is_reported_and_stays_new(place):
    photo(place.phone / "good.jpg")
    bad = place.phone / "bad.HEIC"
    bad.write_bytes(b"\0\0\0\x18ftypheic" + b"\0" * 100)
    stamp = datetime(2026, 12, 26, 12).timestamp()
    os.utime(bad, (stamp, stamp))
    r = place.add([DAY2])
    assert r["added"] == [DAY2] and r["photos"] == 1
    assert len(r["failed"]) == 1 and r["failed"][0].startswith("bad.HEIC")
    assert _names(place.project.workdir / DAY2) == ["good.jpg"]
    assert place.scan()["days"][0]["photos"] == 1
    # Only the bad one is left: no empty set, no leftovers.
    r = place.add([DAY2])
    assert r["added"] == [] and len(r["failed"]) == 1
    assert _hidden(place) == [] and [s["name"] for s in place.project.list_sets()] == [DAY2]


def test_without_the_heic_reader(place, monkeypatch):
    photo(place.phone / "a.jpg")
    src = heic(place.phone / "b.HEIC")
    stamp = datetime(2026, 12, 26, 12).timestamp()
    os.utime(src, (stamp, stamp))
    monkeypatch.setattr(pi, "heic_available", lambda: False)
    assert place.scan()["heic_available"] is False
    r = place.add([DAY2])
    assert r["photos"] == 1 and "pillow-heif" in r["failed"][0]
    monkeypatch.undo()
    assert place.add([DAY2])["converted"] == 1, "added once the reader is there"


def test_cancel_leaves_no_half_set(place):
    photo(place.phone / "old.jpg", "2026:12:24 12:00:00")
    for i in range(6):
        photo(place.phone / f"n{i}.jpg", color=(i, i, i), size=(60 + i, 60))
    state = {"stop": False}

    def progress(done, total, label):
        assert 0 < done <= total
        if label.startswith("n"):
            state["stop"] = True

    r = place.add([DAY1, DAY2], progress=progress, cancelled=lambda: state["stop"])
    assert r["cancelled"] and r["added"] == [DAY1], "the day before it is finished and kept"
    assert _hidden(place) == [] and not (place.project.workdir / DAY2).exists()
    assert not place.project.state_dir(DAY2).exists()
    assert [d["day"] for d in place.scan()["days"]] == [DAY2]


def test_file_still_being_copied(place, monkeypatch):
    p = photo(place.phone / "a.jpg")
    real = pi._collect

    def grow(*a, **k):
        out = real(*a, **k)
        with open(p, "ab") as f:
            f.write(b"more")
        return out
    monkeypatch.setattr(pi, "_collect", grow)
    r = place.add([DAY2])
    assert r["added"] == [] and "still being copied" in r["failed"][0]


def test_voice_only_day_and_repeats(place):
    movie(place.phone / "New Recording.m4a", "2026-12-26T12:00:00", 9)
    r = place.add([DAY2])
    assert r["added"] == [] and r["voice"] == 1
    # Added again on purpose: the same file is not copied twice; another one of that name is kept beside it.
    assert place.add([DAY2], everything=True)["voice"] == 1
    assert _names(place.voice) == [f"{DAY2} New Recording.m4a"]
    movie(place.phone / "x" / "New Recording.m4a", "2026-12-26T14:00:00", 9, b"different")
    place.add([DAY2])
    assert _names(place.voice) == [f"{DAY2} New Recording-2.m4a", f"{DAY2} New Recording.m4a"]


def test_sets_in_downloads(place):
    good = phone_zip(place.downloads / "Kanal.zip")
    phone_zip(place.downloads / "other.zip", "Other", made_on=None)
    (place.downloads / "broken.zip").write_bytes(b"PK nope")
    photo(place.downloads / "private.jpg")
    phone_zip(place.phone / "By cable.zip", "By cable")
    found = place.scan()
    assert sorted(z["name"] for z in found["zips"]) == ["By cable", "Kanal"]
    assert found["days"] == [], "loose files in Downloads are nobody's business"
    r = place.add([], [str(good)])
    assert r["added"] == ["Kanal"] and r["zip_media"] == 1
    assert [z["name"] for z in place.scan()["zips"]] == ["By cable"]
    assert good.is_file()
    # The same set sent again after a new order: same name, same size, still new.
    size = good.stat().st_size
    with zipfile.ZipFile(good) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    with zipfile.ZipFile(good, "w") as z:
        for n, raw in parts.items():
            z.writestr(n, raw.replace(b'"version": "2.0"', b'"version": "2.1"'))
        z.writestr("Kanal/notes.pdf", b"")
    assert size <= good.stat().st_size
    assert "Kanal" in [z["name"] for z in place.scan()["zips"]]
    assert place.add([], [str(good)])["skipped"] == ["notes.pdf"]


def test_folders_that_are_refused_or_skipped(place, tmp_path):
    with pytest.raises(pi.PhoneImportError, match="inside the working directory"):
        pi.check_phone_folder(place.project.workdir, place.project.workdir)
    with pytest.raises(pi.PhoneImportError, match="missing"):
        pi.check_phone_folder(tmp_path / "nope")
    lib = tmp_path / "Photos Library.photoslibrary"
    photo(lib / "originals" / "a.jpg")
    with pytest.raises(pi.PhoneImportError, match="Photos library"):
        pi.check_phone_folder(lib / "originals")
    photo(place.phone / "Mine.photoslibrary" / "a.jpg")
    photo(place.phone / ".hidden" / "a.jpg")
    photo(place.phone / "x_aligned" / "0000.jpg")
    photo(place.phone / "another project" / "set" / "a.jpg")
    (place.phone / "another project" / "fpa_project.json").write_text("{}")
    (place.phone / "raw.DNG").write_bytes(b"raw")
    (place.phone / "IMG_1.AAE").write_bytes(b"edits")
    found = place.scan()
    assert found["days"] == [] and found["unreadable"] == {".dng": 1}
    shutil.rmtree(place.phone)
    assert "missing" in place.scan()["problems"][0]


def test_not_enough_room(place, monkeypatch):
    photo(place.phone / "a.jpg")
    monkeypatch.setattr(pi.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 9, 1))
    with pytest.raises(pi.PhoneImportError, match="Not enough room"):
        place.add([DAY2])


def test_movie_header(tmp_path):
    p = movie(tmp_path / "a.mov", "2026-07-01T23:15:00", 12.5)
    assert pi._movie_header(p) == (datetime(2026, 7, 1, 23, 15), 12.5)
    movie(p, "2026-07-01T23:15:00", 12.5, local="2026-07-01T14:15:00-0700")
    assert pi._movie_header(p) == (datetime(2026, 7, 1, 14, 15), 12.5)
    (tmp_path / "b.mov").write_bytes(b"\0\0\0\x05junkjunk")
    assert pi._movie_header(tmp_path / "b.mov") == (None, None)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg")
def test_movie_header_of_a_real_file(tmp_path):
    import subprocess
    p = tmp_path / "c.mov"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=2:s=64x48:r=10",
                    "-metadata", "creation_time=2026-12-26T12:00:00Z", str(p)], check=True)
    when, seconds = pi._movie_header(p)
    assert abs(seconds - 2) < 0.11
    assert when.astimezone().isoformat()[:10] == "2026-12-26"
    assert when.timestamp() == datetime.fromisoformat("2026-12-26T12:00:00+00:00").timestamp()
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=2:s=64x48:r=10", "-movflags",
                    "use_metadata_tags", "-metadata", "com.apple.quicktime.creationdate=2026-12-26T03:00:00-0900",
                    str(p)], check=True)
    assert pi._movie_header(p)[0] == datetime(2026, 12, 26, 3)


def test_ledger_survives_a_damaged_file(tmp_path):
    path = tmp_path / "phone_imports.json"
    path.write_text("{oops")
    led = pi.Ledger(path)
    led.add(["a|1"])
    pi.Ledger(path).add(["b|2"])
    assert set(pi.Ledger(path).files) == {"a|1", "b|2"}


def test_a_file_dated_before_1970(place):
    # Some importers and cards leave such dates; Windows cannot turn them into local time.
    p = photo(place.phone / "a.jpg")
    os.utime(p, (-86400 * 400,) * 2)
    (place.phone / "b.bmp").write_bytes(b"BM")
    os.utime(place.phone / "b.bmp", (-86400 * 400,) * 2)
    days = place.scan()["days"]
    assert [d["photos"] for d in days] == [1, 1] and days[0]["day"] == DAY2 and days[1]["day"] < "1970"
    place.add([DAY2])
    assert (place.project.workdir / DAY2 / "a.jpg").stat().st_mtime == 0, "or the browser cannot be sent the picture"


def test_the_same_file_twice_in_the_phone_folder_is_added_once(place):
    photo(place.phone / "first" / "IMG_1.JPG")
    movie(place.phone / "first" / "memo.m4a", "2026-12-26T13:00:00", 5)
    shutil.copytree(place.phone / "first", place.phone / "again")
    shutil.copy2(place.phone / "first" / "IMG_1.JPG", place.phone / "IMG_1 2.JPG")
    d = place.scan()["days"][0]
    assert (d["photos"], d["voice"]) == (1, 1)
    r = place.add([DAY2])
    assert (r["photos"], r["voice"]) == (1, 1)
    assert place.scan()["days"] == []


def test_uncompressed_pictures_that_differ_in_one_place(place):
    raw = bytearray(1 << 20)
    for n in ("a.bmp", "b.bmp"):
        raw[200_000] += 1
        (place.phone / n).write_bytes(raw)
    assert sum(d["photos"] for d in place.scan()["days"]) == 2


def test_a_heic_file_with_a_damaged_colour_profile(place):
    im = Image.new("RGB", (64, 64), (10, 200, 10))
    im.info["icc_profile"] = b"junk" * 50
    heic(place.phone / "a.HEIC", im=im)
    r = place.add([DAY2])
    assert r["failed"] == [] and r["converted"] == 1


def test_a_date_is_read_again_once_the_heic_reader_is_there(place, monkeypatch):
    src = heic(place.phone / "a.HEIC", "2026:12:24 12:00:00")
    os.utime(src, (datetime(2026, 12, 26, 12).timestamp(),) * 2)

    def missing(*a, **k):
        raise ImportError("pillow_heif")
    monkeypatch.setattr(pillow_heif, "open_heif", missing)
    assert [d["day"] for d in place.scan()["days"]] == [DAY2]
    monkeypatch.undo()
    assert [d["day"] for d in place.scan()["days"]] == [DAY1]


@pytest.mark.parametrize("name", ["a.jpg", "a.HEIC"])
def test_a_file_whose_contents_arrive_after_its_size(place, monkeypatch, name):
    p = (heic if name.endswith("HEIC") else photo)(place.phone / name)
    real = pi._collect

    def fill(*a, **k):
        out = real(*a, **k)
        os.utime(p, (p.stat().st_mtime + 5,) * 2)
        return out
    monkeypatch.setattr(pi, "_collect", fill)
    r = place.add([DAY2])
    assert r["added"] == [] and "still being copied" in r["failed"][0] and _hidden(place) == []


def test_a_file_locked_only_while_looking_is_not_offered_again(place, monkeypatch):
    photo(place.phone / "a.jpg")
    real, calls = pi._fingerprint, []

    def locked_once(*a):
        calls.append(1)
        if len(calls) == 1:
            raise PermissionError(13, "in use")
        return real(*a)
    monkeypatch.setattr(pi, "_fingerprint", locked_once)
    assert place.add([DAY2])["photos"] == 1
    assert place.scan()["days"] == []


def test_a_locked_ledger_is_not_written_over(tmp_path, monkeypatch):
    path = tmp_path / "phone_imports.json"
    pi.Ledger(path).add(["a|1"])
    real = Path.read_text

    def locked(self, *a, **k):
        if self == path:
            raise PermissionError(13, "in use")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", locked)
    with pytest.raises(OSError):
        pi.Ledger(path).add(["b|2"])
    monkeypatch.undo()
    assert set(pi.Ledger(path).files) == {"a|1"}


def test_stop_during_a_zip(place):
    z = phone_zip(place.downloads / "Kanal.zip")
    stop = []
    r = place.add([], [str(z)], progress=lambda *a: stop.append(1), cancelled=lambda: bool(stop))
    assert r["cancelled"] and r["added"] == [] and _hidden(place) == []
    assert not place.project.state_dir("Kanal").exists() and not (place.project.workdir / "Kanal").exists()
    assert [x["name"] for x in place.scan()["zips"]] == ["Kanal"]


def test_a_zip_that_unpacks_to_more_than_fits(place, monkeypatch):
    z = place.downloads / "Bomb.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("Bomb/a.jpg", bytes(50 << 20))
        f.writestr("Bomb/focal_points.json", json.dumps({"_meta": {"made_on": "phone"}}))
    monkeypatch.setattr(pi, "SPARE_BYTES", 0)
    monkeypatch.setattr(pi.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 9, 40 << 20))
    r = place.add([], [str(z)])
    assert r["added"] == [] and "Not enough room" in r["failed"][0] and _hidden(place) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows locks folders with an open file")
def test_a_new_folder_held_open_for_a_moment(place, monkeypatch):
    import threading
    photo(place.phone / "a.jpg")
    real = pi._write_pictures

    def held(items, folder, run, failed):
        out = real(items, folder, run, failed)
        f = open(folder / "a.jpg", "rb")    # Dropbox or a virus scanner
        threading.Timer(0.5, f.close).start()
        return out
    monkeypatch.setattr(pi, "_write_pictures", held)
    r = place.add([DAY2])
    assert r["added"] == [DAY2] and r["failed"] == []


@pytest.mark.skipif(not shutil.which("node"), reason="node")
def test_dialog_wording_and_first_ticks():
    import subprocess
    js = (Path(__file__).parent.parent / "web" / "src" / "phoneAdd.js").as_uri()
    script = f"""
      import {{ defaultPicks, partsOf, phoneAddMessage, sizeText }} from {json.dumps(js)}
      const r = {{ added: [], photos: 0, clips: 0, voice: 0, live: 0, voice_folder: '/v', failed: [], cancelled: false }}
      console.log(JSON.stringify([
        defaultPicks({{ days: [{{ day: '2026-12-26' }}, {{ day: '2026-12-20' }}],
                        zips: [{{ day: '2026-12-26', path: 'a' }}, {{ day: '2026-12-25', path: 'b' }}] }}),
        defaultPicks({{ days: [], zips: [] }}),
        partsOf({{ photos: 1, clips: 0, voice: 2 }}),
        phoneAddMessage({{ ...r, added: ['D'], photos: 2, clips: 1, voice: 1 }}),
        phoneAddMessage({{ ...r, cancelled: true }}),
        phoneAddMessage({{ ...r, added: ['D'], photos: 1, failed: ['a', 'b', 'c', 'd'] }}),
        [sizeText(10), sizeText(2.5e9)],
      ]))"""
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    picks, none, parts, info, stopped, failed, sizes = json.loads(out.stdout)
    assert picks == {"days": ["2026-12-26"], "zips": ["a"]} and none == {"days": [], "zips": []}
    assert parts == ["1 photo", "2 voice recordings"]
    assert info == {"info": "Added D from the phone: 3 files \u00b7 1 voice recording in /v"}
    assert stopped == {"info": "Stopped; nothing was added"}
    assert failed == {"error": "Added D from the phone: 1 file \u00b7 Could not add a; b; c and 1 more"}
    assert sizes == ["1 MB", "2.5 GB"]


# ---------------------------------------------------------------- API

@pytest.fixture
def client(place, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app
    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    monkeypatch.setenv("FPA_DOWNLOADS", str(place.downloads))
    c = TestClient(api_app.app)
    assert c.post("/workdir/open", json={"path": str(place.project.workdir)}).status_code == 200
    return c


def _events(r):
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


def test_api_round(place, client, tmp_path):
    photo(place.phone / "a.jpg")
    heic(place.phone / "b.HEIC", "2026:12:26 12:01:00")
    found = client.get("/workdir/phone").json()
    assert found["phone_folder"] is None and found["days"] == []

    r = client.post("/workdir/phone/folders", json={"phone_folder": str(place.project.workdir)})
    assert r.status_code == 400 and "inside the working directory" in r.json()["detail"]
    found = client.post("/workdir/phone/folders", json={"phone_folder": str(place.phone)}).json()
    assert [d["day"] for d in found["days"]] == [DAY2]
    r = client.post("/workdir/phone/folders", json={"voice_folder": str(place.phone)})
    assert r.status_code == 400
    r = client.post("/workdir/phone/folders", json={"voice_folder": str(place.phone / "voice")})
    assert r.status_code == 400 and "only read" in r.json()["detail"]

    assert client.post("/workdir/phone/add", json={}).status_code == 400
    ev = _events(client.post("/workdir/phone/add", json={"days": [DAY2]}))
    assert ev[0]["phase"] == "copy" and ev[-1]["complete"] and ev[-1]["added"] == [DAY2]
    assert [e["done"] for e in ev[:-1]] == sorted(e["done"] for e in ev[:-1])
    assert ev[-2]["done"] == ev[-2]["total"]
    assert [s["name"] for s in ev[-1]["sets"]] == [DAY2]
    assert client.get("/workdir/phone").json()["already"] == 2
    session = client.post("/workdir/open-set", json={"name": DAY2}).json()["session"]
    assert [i["filename"] for i in session["images"]] == ["a.jpg", "b.jpg"]

    # A zip picked by hand is not offered from Downloads afterwards; the run can be repeated.
    z = phone_zip(place.downloads / "Kanal.zip")
    assert client.get("/workdir/phone").json()["zips"][0]["name"] == "Kanal"
    assert client.post("/workdir/import-archive", json={"path": str(z)}).status_code == 200
    assert client.get("/workdir/phone").json()["zips"] == []
    ev = _events(client.post("/workdir/phone/add", json={"days": ["2020-01-01"]}))
    assert ev[-1]["phase"] == "error"
    assert client.post("/workdir/phone/cancel").json() == {"ok": True}
    assert "heic" in {c["id"] for c in client.get("/diagnostics").json()["checks"]}


# ---------- a large set, sent in parts (X.zip.001, X.zip.002...)
def in_parts(whole: Path, count: int, name: str) -> list[Path]:
    data = whole.read_bytes()
    whole.unlink()
    size = -(-len(data) // count)
    out = [whole.with_name(f"{name}.zip.{i + 1:03d}") for i in range(count)]
    for i, p in enumerate(out):
        p.write_bytes(data[i * size:(i + 1) * size])
    return out


def test_a_set_in_parts_is_one_set(place):
    whole = phone_zip(place.downloads / "Kanal.zip")
    size = whole.stat().st_size
    parts = in_parts(whole, 5, "Kanal at 2026-12-30 13.02.05")
    found = place.scan()
    assert [(z["name"], z["path"], z["bytes"], z["media"]) for z in found["zips"]] == [("Kanal", str(parts[0]), size, 1)]
    assert found["problems"] == []
    seen = []
    r = place.add([], [str(parts[0])], progress=lambda *a: seen.append(a))
    assert r["added"] == ["Kanal"] and r["zip_media"] == 1 and r["failed"] == []
    assert (place.project.workdir / "Kanal" / "a.jpg").is_file()
    assert place.scan()["zips"] == [], "offered once"
    assert all(p.is_file() for p in parts)
    # Any part names the set, as when all of them are dropped on the window.
    assert place.project.import_archive(parts[3]) == "Kanal-2"


@pytest.mark.parametrize("missing", [0, 2, 4])
def test_a_part_that_is_missing_is_said(place, missing):
    parts = in_parts(phone_zip(place.downloads / "Kanal.zip"), 5, "Kanal at 2026-12-30 13.02.05")
    kept = parts[missing].read_bytes()
    parts[missing].unlink()
    found = place.scan()
    assert found["zips"] == []
    assert len(found["problems"]) == 1 and f"13.02.05.zip is not complete: part {missing + 1} is missing" in found["problems"][0]
    if missing:
        with pytest.raises(ValueError, match="not complete"):
            place.project.import_archive(parts[0])
    parts[missing].write_bytes(kept)    # it arrives after all
    assert [z["name"] for z in place.scan()["zips"]] == ["Kanal"]


@pytest.mark.skipif(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs file permissions")
def test_a_part_that_cannot_be_read_is_not_called_missing(place):
    parts = in_parts(phone_zip(place.downloads / "Kanal.zip"), 3, "Kanal at 2026-12-30 13.02.05")
    parts[1].chmod(0)
    try:
        said = place.scan()["problems"]
        assert len(said) == 1 and "cannot be read now" in said[0] and "missing" not in said[0]
        with pytest.raises(ValueError, match="cannot be read now"):
            place.project.import_archive(parts[0])
    finally:
        parts[1].chmod(0o644)
    assert [z["name"] for z in place.scan()["zips"]] == ["Kanal"]


def test_a_wrong_part_leaves_nothing(place):
    parts = in_parts(phone_zip(place.downloads / "Kanal.zip"), 5, "Kanal at 2026-12-30 13.02.05")
    parts[1].write_bytes(bytes(parts[1].stat().st_size))
    r = place.add([], [str(parts[0])])
    assert r["added"] == [] and len(r["failed"]) == 1
    assert not (place.project.workdir / "Kanal").exists()


def test_someone_elses_parts_are_not_mentioned(place):
    (place.downloads / "backup.zip.001").write_bytes(b"PK nope")
    found = place.scan()
    assert found["zips"] == [] and found["problems"] == []
