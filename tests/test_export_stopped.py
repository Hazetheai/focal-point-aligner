"""An export that is stopped (the app quits, a crash, a full disk) leaves no half file under a final name,
keeps the export of before until the new one is rendered, and counts as exported only when it is whole."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PIL import Image

import aligner_core
import in_place
from aligner_core import FocalPointAlignerCore, ffmpeg_available
from batch import folder_is_aligned
from project import Project

pytestmark = pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")

_RUN = """
import os, sys
sys.path.insert(0, sys.argv[1])
import aligner_core
from project import Project
stop, n = int(sys.argv[3]), 0
core = aligner_core.FocalPointAlignerCore(Project(sys.argv[2]).core_config("set", 64, 48))
def count(event, args):
    global n
    if event in ("os.rename", "os.remove", "os.rmdir", "os.mkdir", "subprocess.Popen") or (
            event == "open" and args[1] and set(str(args[1])) & set("wax+")):
        n += 1
        if n == stop:
            os._exit(9)     # nothing is tidied up, as with kill -9
sys.addaudithook(count)
core.export_aligned(core.output_folder)
print(n)
"""


def _export(work, stop=0):
    return subprocess.run([sys.executable, "-B", "-c", _RUN, str(Path(aligner_core.__file__).parent), str(work), str(stop)],
                          capture_output=True, text=True)


def _open(work):
    return FocalPointAlignerCore(Project(work).core_config("set", 64, 48))


def _files(work):
    """The numbered files a reader of the export folder sees."""
    out = Path(work) / "set_aligned"
    return {p.name: p.read_bytes() for p in out.iterdir() if p.is_file() and p.suffix != ".json" and p.name[0] != "."} if out.is_dir() else {}


def _status(work):
    return Project(work).list_sets()[0]["status"]


@pytest.fixture
def made(tmp_path):
    """Two pictures and a clip; the clip and one picture change places and framing for a second export."""
    work = tmp_path / "first"
    (work / "set").mkdir(parents=True)
    for i, name in enumerate(("a.jpg", "b.jpg")):
        Image.linear_gradient("L").resize((80, 60)).rotate(90 * i).convert("RGB").save(work / "set" / name)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=80x60:r=10:d=1", "-pix_fmt", "yuv420p",
                    str(work / "set" / "c.mp4")], check=True)
    core = _open(work)
    core.focal_points = {0: (20, 20), 1: (40, 30), 2: (30, 30)}
    core.save_focal_points()
    return work


@pytest.mark.parametrize("again", [False, True])
def test_a_stopped_export_leaves_no_half_file_and_is_not_exported(made, tmp_path, again):
    if again:
        assert _export(made).returncode == 0
        core = _open(made)
        assert core.apply_arrange_order([2, 0, 1])
        core.navigate_to(1)
        core.set_focal_point(20, 20, framing="place", place_x=0.4, place_y=0.5)
        core.save_focal_points()
    before = _files(made)

    def fresh(n):
        shutil.copytree(made, tmp_path / str(n))
        return tmp_path / str(n)

    done = _export(whole := fresh(0))
    assert done.returncode == 0, done.stderr
    total, after = int(done.stdout), _files(whole)
    assert sorted(after) == (["0000.mp4", "0001.png", "0002.jpg"] if again else ["0000.jpg", "0001.jpg", "0002.mp4"])

    def stopped(stop):
        work = fresh(stop)
        assert _export(work, stop).returncode == 9
        there, status = _files(work), _status(work)
        for name, data in there.items():
            assert data in (before.get(name), after.get(name)), (stop, name)
        if there not in (before, after):
            assert status != "exported", stop
            assert not folder_is_aligned(work / "set") and not _open(work).export_matches_order()
        # The next export makes it whole and leaves nothing behind.
        assert _export(work).returncode == 0
        assert _files(work) == after and _status(work) == "exported"
        assert sorted(p.name for p in (work / "set_aligned").iterdir()) == [*sorted(after), "fpa_export.json"], stop
        return there == before, status

    with ThreadPoolExecutor(8) as pool:
        ends = list(pool.map(stopped, range(1, total + 1)))
    assert any(kept for kept, _ in ends) and any(not kept for kept, _ in ends)
    if again:   # stopped while rendering: the export of before is whole
        assert ends[0] == (True, "exported")


def test_a_file_open_in_another_program_is_reported_and_the_rest_is_exported(made, monkeypatch):
    """Windows, while Montage plays 0001.jpg: it stays, and the set is not exported until all files are there."""
    assert _export(made).returncode == 0
    old = _files(made)
    core = _open(made)
    for i in range(3):
        core.navigate_to(i)
        core.set_focal_point(50, 40, crop_scale=0.5)
    core.save_focal_points()
    real, errors = os.replace, []

    def replace(src, dest):
        if Path(dest).name == "0001.jpg" and Path(src).name == "0001.jpg":
            raise PermissionError(13, "in use")
        return real(src, dest)

    def export():
        return core.export_aligned(core.output_folder, progress_callback=lambda *a, error=None: errors.append(error))

    with monkeypatch.context() as m:
        m.setattr(os, "replace", replace)
        assert export() == 2
    assert [e for e in errors if e] and "0001.jpg is open in another program" in next(e for e in errors if e)
    now = _files(made)
    assert now["0001.jpg"] == old["0001.jpg"] and now["0000.jpg"] != old["0000.jpg"]
    assert _status(made) == "in_progress" and core.export_status()["reason"] == "missing"
    assert export() == 3
    assert _status(made) == "exported" and core.export_matches_order()


def test_an_old_file_that_cannot_be_removed_is_reported(made, monkeypatch):
    """Windows, while Montage plays 0001.jpg: that picture is a .png now, so the old .jpg would stay beside it."""
    assert _export(made).returncode == 0
    core = _open(made)
    core.set_framing(1, framing="place")
    real, errors = Path.unlink, []

    def unlink(self, *args, **kwargs):
        if self.name == "0001.jpg":
            raise PermissionError(13, "in use")
        return real(self, *args, **kwargs)

    def export():
        return core.export_aligned(core.output_folder, progress_callback=lambda *a, error=None: errors.append(error))

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", unlink)
        assert export() == 3
    assert "0001.jpg of an earlier export is open in another program" in "".join(e for e in errors if e)
    assert {"0001.jpg", "0001.png"} <= set(_files(made))
    assert _status(made) == "in_progress" and core.export_status()["reason"] == "missing"
    assert export() == 3
    assert "0001.jpg" not in _files(made) and _status(made) == "exported"


def test_a_whole_export_does_not_fail_while_dropbox_looks_into_its_folder(made, monkeypatch):
    """Windows: the empty ``.fpa_export`` could not be removed at once, and the finished export ended in an error."""
    core = _open(made)
    staging = core.output_folder / in_place.EXPORT_STAGING
    real, refused = Path.rmdir, []

    def rmdir(self):
        if self == staging and len(refused) < 2:
            refused.append(1)
            raise PermissionError(13, "in use")
        real(self)

    monkeypatch.setattr(Path, "rmdir", rmdir)
    assert core.export_aligned(core.output_folder) == 3
    assert len(refused) == 2 and not staging.exists() and _status(made) == "exported"


def test_a_whole_export_is_no_error_when_its_empty_folder_stays_open_elsewhere(made, monkeypatch):
    """Windows, held for longer than the app tries: all files were there, but the export ended in an error, and so
    did the next one."""
    core = _open(made)
    staging = core.output_folder / in_place.EXPORT_STAGING
    real = Path.rmdir

    def rmdir(self):
        if self == staging:
            raise PermissionError(13, "in use")
        real(self)

    with monkeypatch.context() as m:
        m.setattr(Path, "rmdir", rmdir)
        for _ in range(2):
            assert core.export_aligned(core.output_folder) == 3
            assert list(staging.iterdir()) == [] and _status(made) == "exported"
    assert core.export_aligned(core.output_folder) == 3 and not staging.exists()


def test_an_export_that_makes_nothing_keeps_the_one_before(made, monkeypatch):
    assert _export(made).returncode == 0
    old = _files(made)
    core = _open(made)
    monkeypatch.setattr(core, "align_single_image", lambda *a, **k: False)
    monkeypatch.setattr(core, "align_single_video", lambda *a, **k: (False, "no"))
    assert core.export_aligned(core.output_folder) == 0
    assert _files(made) == old and _status(made) == "exported"


def test_a_full_disk_during_a_clip_keeps_the_export_before(made, monkeypatch):
    assert _export(made).returncode == 0
    old = _files(made)
    core = _open(made)
    monkeypatch.setattr(core, "align_single_video", lambda *a, **k: (False, "x.mp4: No space left on device"))
    with pytest.raises(RuntimeError, match="disk is full"):
        core.export_aligned(core.output_folder)
    assert _files(made) == old and _status(made) == "exported"
    assert not (core.output_folder / in_place.EXPORT_STAGING).exists()


def test_two_exports_at_once_are_refused(made):
    core = _open(made)
    core.output_folder.mkdir(exist_ok=True)
    with in_place.folder_lock(core.output_folder) as free:
        assert free
        with pytest.raises(RuntimeError, match="exported already"):
            core.export_aligned(core.output_folder)
    assert core.export_aligned(core.output_folder) == 3
