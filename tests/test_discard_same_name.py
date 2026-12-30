"""Two files of one name set aside one after the other: neither is lost, and both can be brought back."""
import json
import os
import shutil
import subprocess
import unicodedata

import cv2
import numpy as np
import pytest

import aligner_core
from aligner_core import FocalPointAlignerCore

NFC, NFD = (lambda s: unicodedata.normalize("NFC", s)), (lambda s: unicodedata.normalize("NFD", s))


def _img(path, shade):
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", np.full((40, 60, 3), shade, np.uint8))
    path.write_bytes(buf.tobytes())   # cv2.imwrite cannot write "Küche" on Windows


def _open(folder):
    return FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(folder.parent / "out"),
                                  "target_width": 40, "target_height": 30})


def _index(core, name):
    return next(i for i, f in enumerate(core.image_files) if f.name == name)


def _discard(core, name):
    core.current_idx = _index(core, name)
    core.discard_current()


def _focal(core, name, x):
    i = _index(core, name)
    core.focal_points[i] = (x, x)
    core.completed.add(i)
    core.save_focal_points()


def _shades(folder):
    """The shade of every picture under ``folder``: which ones are still there, whatever their names."""
    return sorted(int(cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), 1)[0, 0, 0]) for p in folder.rglob("*.png"))


@pytest.mark.parametrize("first,second,older", [
    ("a.png", "a.png", "a_2.png"),
    (NFC("Küche.png"), NFC("Küche.png"), NFC("Küche_2.png")),
    (NFC("Küche.png"), NFD("Küche.png"), NFC("Küche_2.png")),   # one name to a Mac, and to Dropbox
    ("Garden.png", "garden.png", "Garden_2.png"),               # one name to Windows and a Mac
], ids=["plain", "umlaut", "umlaut-from-a-mac", "capitals"])
def test_both_are_kept_listed_and_brought_back(tmp_path, first, second, older):
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    _img(folder / first, 100)
    (folder / "montage.json").write_text(json.dumps({"assets": {first: {"tags": ["old"]}}}), encoding="utf-8")
    core = _open(folder)
    _focal(core, first, 11)
    _discard(core, first)

    _img(folder / second, 200)   # another picture of that name comes into the folder
    core = _open(folder)
    _focal(core, second, 22)
    _discard(core, second)
    assert _shades(folder) == [1, 100, 200]
    assert core.discarded_names() == sorted([older, second])

    core = _open(folder)         # also after closing the app
    assert core.discarded_names() == sorted([older, second])
    for name in (second, older):
        assert core.restore_discarded(name) == (True, None)
    assert core.discarded_names() == [] and _shades(folder / "discarded") == []
    core = _open(folder)
    assert {f.name: core.focal_points[i][0] for i, f in enumerate(core.image_files) if i in core.focal_points} \
        == {older: 11, second: 22}
    assert json.loads((folder / "montage.json").read_text(encoding="utf-8"))["assets"][older]["tags"] == ["old"]


def test_three_of_one_name(tmp_path):
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    for shade in (50, 100, 150):
        _img(folder / "a.png", shade)
        _discard(_open(folder), "a.png")
    assert _shades(folder / "discarded") == [50, 100, 150]
    assert _open(folder).discarded_names() == ["a.png", "a_2.png", "a_3.png"]


def test_a_name_of_a_file_that_is_only_away_is_not_taken(tmp_path):
    """a_2.png is not synced yet: its focal point must not go to the picture that was a.png."""
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    (folder / "focal_points.json").write_text(json.dumps({"_meta": {"version": "2.0"}, "a_2.png": {"focal_x": 7, "focal_y": 7}}))
    for shade in (50, 100):
        _img(folder / "a.png", shade)
        _discard(_open(folder), "a.png")
    core = _open(folder)
    assert core.discarded_names() == ["a.png", "a_3.png"]
    assert core.foreign_orphans["a_2.png"]["focal_x"] == 7


def test_a_file_nobody_listed_is_kept_and_stays_unlisted(tmp_path):
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    _img(folder / "a.png", 100)
    _img(folder / "discarded" / "a.png", 50)
    core = _open(folder)
    _discard(core, "a.png")
    assert _shades(folder / "discarded") == [50, 100]
    assert core.discarded_names() == ["a.png"]


def test_a_file_in_use_leaves_everything_as_it_was_listed(tmp_path, monkeypatch):
    """The second one cannot be moved (open in another program): it stays in the set, the first stays in the list."""
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    _img(folder / "a.png", 50)
    _discard(_open(folder), "a.png")
    _img(folder / "a.png", 100)
    core = _open(folder)
    real = os.replace

    def busy(src, dest):
        if os.fspath(src) == str(folder / "a.png"):
            raise PermissionError(32, "in use")
        return real(src, dest)

    with monkeypatch.context() as m:
        m.setattr(aligner_core.os, "replace", busy)
        with pytest.raises(PermissionError):
            _discard(core, "a.png")
    core = _open(folder)
    assert "a.png" in [f.name for f in core.image_files] and _shades(folder) == [1, 50, 100]
    assert len(core.discarded_names()) == 1
    assert core.restore_discarded(core.discarded_names()[0]) == (True, None)


def test_a_first_one_among_the_damaged_files_stays_in_the_list(tmp_path):
    """The list can name a file in discarded/invalid (one this computer could not read then)."""
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    _img(folder / "discarded" / "invalid" / "a.png", 50)
    (folder / "focal_points.json").write_text(json.dumps({"_meta": {"version": "2.0"}, "discarded": ["a.png"]}))
    _img(folder / "a.png", 100)
    core = _open(folder)
    _discard(core, "a.png")
    assert _shades(folder / "discarded") == [50, 100]
    assert core.discarded_names() == ["a.png", "a_2.png"]
    for name in ("a.png", "a_2.png"):
        assert core.restore_discarded(name) == (True, None)


@pytest.mark.parametrize("name", ["broken.jpg", NFC("Küche.jpg")])
def test_damaged_files_of_one_name_are_both_kept(tmp_path, name):
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    for text in (b"first", b"second", b"third"):
        (folder / name).write_bytes(text)
        assert [f.name for f in _open(folder).image_files] == ["z.png"]
    assert sorted(p.read_bytes() for p in (folder / "discarded" / "invalid").iterdir()) == [b"first", b"second", b"third"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_undo_of_stills_brings_back_its_own_clip(tmp_path):
    """Stills with Keep the clip off set the clip aside; a clip of that name was there already."""
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    clips = []
    for size in ("64x48", "96x48"):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=10", "-frames:v", "10",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(folder / "walk.mp4")], check=True)
        clips.append((folder / "walk.mp4").read_bytes())
        core = _open(folder)
        if size == "64x48":
            _discard(core, "walk.mp4")
    done = core.extract_stills(_index(core, "walk.mp4"), [{"start": 0, "end": 9, "count": 2}], keep_clip=False)
    assert core.discarded_names() == ["walk.mp4", "walk_2.mp4"]
    core.undo_stills(done["token"])
    assert (folder / "walk.mp4").read_bytes() == clips[1]
    assert (folder / "discarded" / "walk_2.mp4").read_bytes() == clips[0]
    assert core.discarded_names() == ["walk_2.mp4"]


def test_what_the_new_picture_gets_is_not_the_discarded_one_s(tmp_path):
    """The new a.png gets its own focal point and tags, and the app is closed before it is discarded too."""
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    _img(folder / "a.png", 100)
    montage = folder / "montage.json"
    montage.write_text(json.dumps({"assets": {"a.png": {"tags": ["old"]}}}), encoding="utf-8")
    core = _open(folder)
    _focal(core, "a.png", 11)
    _discard(core, "a.png")

    _img(folder / "a.png", 200)
    core = _open(folder)
    assert core.discarded_names() == ["a_2.png"]
    _focal(core, "a.png", 22)
    side = json.loads(montage.read_text(encoding="utf-8"))
    side["assets"]["a.png"]["tags"] = ["new"]
    montage.write_text(json.dumps(side), encoding="utf-8")

    core = _open(folder)
    assert core.restore_discarded("a_2.png") == (True, None)   # it need not wait for the new one to go
    core = _open(folder)
    assert {f.name: core.focal_points[i][0] for i, f in enumerate(core.image_files) if i in core.focal_points} \
        == {"a.png": 22, "a_2.png": 11}
    tags = {n: e["tags"] for n, e in json.loads(montage.read_text(encoding="utf-8"))["assets"].items()}
    assert tags == {"a.png": ["new"], "a_2.png": ["old"]}


def test_a_discard_from_another_computer_half_synced_is_left_alone(tmp_path):
    """The list and discarded/a.png are here already, a.png is not gone yet: the same picture, not a second one."""
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    _img(folder / "a.png", 100)
    _discard(_open(folder), "a.png")
    shutil.copy(folder / "discarded" / "a.png", folder / "a.png")
    assert _open(folder).discarded_names() == ["a.png"]


class _Stopped(BaseException):
    """The app is ended here."""


@pytest.mark.parametrize("at", ["before", "after"])
def test_the_app_stopped_while_the_first_one_gets_its_number(tmp_path, monkeypatch, at):
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    _img(folder / "a.png", 50)
    core = _open(folder)
    _focal(core, "a.png", 11)
    _discard(core, "a.png")
    first = (folder / "discarded" / "a.png").read_bytes()
    (folder / "a.png").write_bytes(first)   # the same picture: opening does not part them
    core = _open(folder)
    real = os.replace

    def stop(src, dest):
        if os.fspath(dest) == str(folder / "discarded" / "a_2.png"):
            if at == "after":
                real(src, dest)
            raise _Stopped
        return real(src, dest)

    with monkeypatch.context() as m:
        m.setattr(aligner_core.os, "replace", stop)
        with pytest.raises(_Stopped):
            _discard(core, "a.png")
    core = _open(folder)
    assert _shades(folder) == [1, 50, 50]
    assert core.discarded_names() == [{"before": "a.png", "after": "a_2.png"}[at]]
    assert core.discarded_entries[core.discarded_names()[0]]["focal_x"] == 11


def test_a_first_one_in_use_stays_listed_as_it_was(tmp_path, monkeypatch):
    """The one set aside before cannot get its number: nothing moves, and opening the folder still works."""
    folder = tmp_path / "set"
    _img(folder / "z.png", 1)
    _img(folder / "a.png", 50)
    _discard(_open(folder), "a.png")
    _img(folder / "a.png", 100)
    real = os.replace

    def busy(src, dest):
        if os.fspath(src) == str(folder / "discarded" / "a.png"):
            raise PermissionError(32, "in use")
        return real(src, dest)

    with monkeypatch.context() as m:
        m.setattr(aligner_core.os, "replace", busy)
        core = _open(folder)
        with pytest.raises(PermissionError):
            _discard(core, "a.png")
    assert core.discarded_names() == ["a.png"]
    assert json.loads((folder / "focal_points.json").read_text(encoding="utf-8"))["discarded"] == ["a.png"]
    assert _shades(folder / "discarded") == [50] and "a.png" in [f.name for f in core.image_files]
