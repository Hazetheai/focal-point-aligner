"""Work in place: export replaces the media in their own folder, numbered in the chosen order."""

from __future__ import annotations

import json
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
import tags as montage_tags
from aligner_core import IN_PLACE_STAGING, FocalPointAlignerCore
from project import Project


def _img(path: Path, color=(200, 40, 40), size=(80, 60)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG")


@pytest.fixture
def fake_trash(tmp_path, monkeypatch):
    """Trash = a folder in tmp_path, so tests never touch the real Trash."""
    bin_ = tmp_path / "Trash"
    bin_.mkdir()

    def trash(path):
        path = Path(path)
        shutil.move(str(path), str(bin_ / path.name))

    monkeypatch.setattr(aligner_core, "move_to_trash", trash)
    return bin_


@pytest.fixture
def archive(tmp_path):
    folder = tmp_path / "elsewhere" / "archive"
    for i in range(4):
        _img(folder / f"img{i}.jpg", color=(40 * i, 80, 120))
    proj = Project(tmp_path / "work")
    proj.add_sources([folder])
    proj.set_mode("in_place")
    return proj, folder


def _media(folder: Path):
    return sorted(f.name for f in folder.iterdir() if f.is_file() and f.suffix.lower() in (".jpg", ".png"))


def test_mode_is_saved_and_reaches_the_core(archive):
    proj, folder = archive
    assert Project(proj.workdir).mode == "in_place"
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    assert core.export_mode == "in_place"
    assert core.session_snapshot()["export_mode"] == "in_place"
    assert not proj.output_dir("archive").exists(), "in place never makes <set>_aligned"
    info = proj.list_sets()[0]
    assert info["output"] == str(folder)
    with pytest.raises(ValueError):
        proj.set_mode("bogus")


def test_export_in_place_replaces_numbers_and_trashes(archive, fake_trash):
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    montage_tags.edit_tags(core.sidecar_folder, ["img0.jpg"], add=["sunset"])

    core.navigate_to(0)
    core.set_focal_point(20, 20)
    core.confirm_and_save()
    core.navigate_to(0)
    ok, err = core.duplicate_current()          # img0__dup.jpg (symlink in state/media)
    assert ok, err
    idx2 = [f.name for f in core.image_files].index("img2.jpg")
    core.navigate_to(idx2)
    core.set_focal_point(40, 30, framing="place", place_x=0.5)
    core.confirm_and_save()
    idx1 = [f.name for f in core.image_files].index("img1.jpg")
    core.navigate_to(idx1)
    core.discard_current()
    # Order: img2, img0, img0__dup, img3 (img3 has no focal)
    names = [f.name for f in core.image_files]
    order = [names.index(n) for n in ("img2.jpg", "img0.jpg", "img0__dup.jpg", "img3.jpg")]
    assert core.apply_arrange_order(order)
    img3_bytes = (folder / "img3.jpg").read_bytes()

    report = core.export_in_place("landscape")

    expected = ["0000_img2.png", "0001_img0.jpg", "0002_img0__dup.jpg", "0003_img3.jpg"]
    assert _media(folder) == expected
    assert report["exported"] == 3 and report["kept"] == 1
    assert sorted(p.name for p in fake_trash.iterdir()) == ["img0.jpg", "img1.jpg", "img2.jpg"]
    assert not (folder / IN_PLACE_STAGING).exists()
    # Rendered at the target size; the item without a focal keeps its pixels.
    assert Image.open(folder / "0001_img0.jpg").size == (40, 30)
    assert Image.open(folder / "0000_img2.png").mode == "RGBA"
    assert (folder / "0003_img3.jpg").read_bytes() == img3_bytes
    # The session reloaded on the new names, in order, with focal data reset.
    assert [f.name for f in core.image_files] == expected
    assert core.focal_points == {}
    assert core.in_place_exported
    assert core.original_names["0001_img0.jpg"] == "img0.jpg"
    assert core.discarded == set()
    # Tags follow the file.
    tagged = montage_tags.folder_tags(core.sidecar_folder, expected)["files"]
    assert tagged["0001_img0.jpg"] == ["sunset"]
    assert tagged["0002_img0__dup.jpg"] == ["sunset"], "the duplicate's tags came into the folder"
    assert not (proj.state_dir("archive") / "media" / "montage.json").exists()
    data = json.loads(core.json_path.read_text())
    assert data["order"] == expected
    assert data["arrangements"] == {"original": expected}
    info = proj.list_sets()[0]
    assert info["status"] == "exported" and info["media_count"] == 4


def test_second_export_renumbers_without_stacking(archive, fake_trash):
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    core.export_in_place("landscape")             # rename only (no focals)
    assert _media(folder) == ["0000_img0.jpg", "0001_img1.jpg", "0002_img2.jpg", "0003_img3.jpg"]
    assert list(fake_trash.iterdir()) == []       # nothing replaced, nothing trashed
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    assert core.apply_arrange_order([3, 2, 1, 0])
    core.navigate_to(0)
    core.set_focal_point(20, 15)
    core.confirm_and_save()
    core.export_in_place("landscape")
    assert _media(folder) == ["0000_img3.jpg", "0001_img2.jpg", "0002_img1.jpg", "0003_img0.jpg"]
    assert [p.name for p in fake_trash.iterdir()] == ["0003_img3.jpg"]   # its name before this export


def test_original_kept_when_it_cannot_be_trashed(archive, monkeypatch):
    proj, folder = archive

    def refuse(path):
        raise OSError("no Trash on this drive")

    monkeypatch.setattr(aligner_core, "move_to_trash", refuse)
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    core.navigate_to(0)
    core.set_focal_point(20, 20)
    core.confirm_and_save()
    report = core.export_in_place("landscape")
    assert report["exported"] == 0 and report["errors"]
    assert Image.open(folder / "0000_img0.jpg").size == (80, 60)   # original pixels, renamed
    assert len(_media(folder)) == 4


def test_unfinished_staging_refuses(archive, fake_trash):
    proj, folder = archive
    _img(folder / IN_PLACE_STAGING / "0000_img0.jpg")
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    with pytest.raises(RuntimeError, match="did not finish"):
        core.export_in_place("landscape")
    assert _media(folder) == ["img0.jpg", "img1.jpg", "img2.jpg", "img3.jpg"]


def test_api_mode_and_export_choice(tmp_path, archive, fake_trash, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    proj, folder = archive
    client = TestClient(api_app.app)
    r = client.post("/workdir/open", json={"path": str(proj.workdir)})
    assert r.json()["mode"] == "in_place"
    r = client.post("/workdir/mode", json={"mode": "copy"})
    assert r.json()["mode"] == "copy"
    r = client.post("/workdir/open-set", json={"name": "archive"})
    assert r.json()["session"]["export_mode"] == "copy"
    r = client.post("/workdir/mode", json={"mode": "in_place"})
    assert api_app._session.export_mode == "in_place"
    client.post("/focal", json={"x": 20, "y": 20, "confirm": True})

    # The export dialog can still choose a copy for this export.
    r = client.post("/export", json={"orientation": "landscape", "mode": "copy"})
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["mode"] == "copy"
    assert list(proj.output_dir("archive").glob("*.jpg"))
    assert _media(folder) == ["img0.jpg", "img1.jpg", "img2.jpg", "img3.jpg"]

    r = client.post("/export", json={"orientation": "landscape"})
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    last = events[-1]
    assert last["mode"] == "in_place" and last["complete"]
    assert [im["filename"] for im in last["session"]["images"]][0] == "0000_img0.jpg"
    assert _media(folder)[0] == "0000_img0.jpg"
    assert client.post("/export", json={"mode": "bogus"}).status_code == 400


def test_duplicate_without_a_focal_gets_its_own_copy(archive, fake_trash):
    """The duplicate is a link to its original, which moves (or goes to the Trash) in the same export."""
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    core.navigate_to(0)
    assert core.duplicate_current()[0]          # img0__dup.jpg, no focal
    pixels = (folder / "img0.jpg").read_bytes()
    core.navigate_to(0)
    core.set_focal_point(20, 20)                # only the original has one: it is replaced
    core.confirm_and_save()
    report = core.export_in_place("landscape")
    assert report["errors"] == []
    assert _media(folder) == ["0000_img0.jpg", "0001_img0__dup.jpg", "0002_img1.jpg", "0003_img2.jpg", "0004_img3.jpg"]
    assert (folder / "0001_img0__dup.jpg").read_bytes() == pixels
    assert not (folder / IN_PLACE_STAGING).exists()


def test_one_file_that_cannot_be_moved_does_not_stop_the_rest(archive, fake_trash, monkeypatch):
    """img2 is open in another program (Windows): it keeps its name, everything else is finished."""
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    core.navigate_to(0)
    core.set_focal_point(20, 20)
    core.confirm_and_save()
    core.navigate_to(3)
    core.set_hold(3, 30)                        # kept as it is, with its own setting
    real = aligner_core.replace_when_free

    def locked(src, dest):
        if Path(src).name == "img2.jpg":
            raise PermissionError(13, "in use")
        real(src, dest)

    monkeypatch.setattr(aligner_core, "replace_when_free", locked)
    report = core.export_in_place("landscape")
    assert _media(folder) == ["0000_img0.jpg", "0001_img1.jpg", "0003_img3.jpg", "img2.jpg"]
    assert not (folder / IN_PLACE_STAGING).exists()
    assert [e["filename"] for e in report["errors"]] == ["img2.jpg"]
    assert [f.name for f in core.image_files] == ["0000_img0.jpg", "0001_img1.jpg", "img2.jpg", "0003_img3.jpg"]
    assert core.hold_of(3) == 30
    assert core.focal_points == {}


def test_name_too_long_for_a_number_is_kept(tmp_path, fake_trash):
    folder = tmp_path / "set"
    # (Windows counts the whole path, up to 259 characters)
    long = "n" * min(248, 259 - len(str(folder / ".jpg")) if os.name == "nt" else 248) + ".jpg"
    _img(folder / long)
    _img(folder / "b.jpg")
    core = FocalPointAlignerCore({"input_folder": str(folder), "target_width": 40, "target_height": 30,
                                  "export_mode": "in_place"})
    for i in range(2):
        core.navigate_to(i)
        core.set_focal_point(20, 20)
    core.save_focal_points()
    report = core.export_in_place("landscape")
    assert _media(folder) == ["0000_b.jpg", long]
    assert report["exported"] == 1 and report["errors"][0]["filename"] == long
    assert core.focal_points == {1: (20, 20)}, "still to do: its focal point stays"


def test_stopped_while_rendering_leaves_nothing_behind(archive, fake_trash, monkeypatch):
    """The app was closed while the pictures were rendered: no original was touched, so the next
    export starts again instead of asking to move half of the renders into the folder."""
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    core.navigate_to(0)
    core.set_focal_point(20, 20)
    core.confirm_and_save()
    staging = folder / IN_PLACE_STAGING
    _img(staging / "0000_img0.jpg")
    (staging / in_place.MARKER).write_text("0", encoding="utf-8")   # another run's
    with monkeypatch.context() as m:
        m.setattr(core, "align_single_image", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
        with pytest.raises(KeyboardInterrupt):
            core.export_in_place("landscape")
    assert not staging.exists()
    assert _media(folder) == ["img0.jpg", "img1.jpg", "img2.jpg", "img3.jpg"]
    assert core.export_in_place("landscape")["exported"] == 1
    assert _media(folder)[0] == "0000_img0.jpg"


def test_a_damaged_file_nobody_discarded_is_not_trashed(archive, fake_trash):
    proj, folder = archive
    (folder / "half.jpg").write_bytes(b"cut off")
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    assert "half.jpg" not in [f.name for f in core.image_files]
    core.save_focal_points()
    FocalPointAlignerCore(proj.core_config("archive", 40, 30)).export_in_place("landscape")
    assert (folder / "half.jpg").read_bytes() == b"cut off"
    assert list(fake_trash.iterdir()) == []


def test_a_missing_files_focal_point_does_not_land_on_a_new_picture(tmp_path, fake_trash):
    """focal_points.json keeps the entries of files that are gone; one can have the name a picture gets."""
    folder = tmp_path / "set"
    _img(folder / "a.jpg")
    (folder / "focal_points.json").write_text(json.dumps({
        "_meta": {"version": "2.0"}, "a.jpg": {"focal_x": 9, "focal_y": 9}, "gone.jpg": {"focal_x": 3, "focal_y": 3},
        "0000_a.jpg": {"focal_x": 70, "focal_y": 50}}))
    core = FocalPointAlignerCore({"input_folder": str(folder), "target_width": 40, "target_height": 30,
                                  "export_mode": "in_place"})
    core.export_in_place()
    assert [f.name for f in core.image_files] == ["0000_a.jpg"] and core.focal_points == {}
    assert json.loads((folder / "focal_points.json").read_text())["gone.jpg"]["focal_x"] == 3


# ---------------------------------------------------------------- stopped halfway

_RUN = """
import os, sys, pathlib
sys.path.insert(0, sys.argv[1])
import aligner_core
base, stop, n = pathlib.Path(sys.argv[2]), int(sys.argv[3]), 0
aligner_core.move_to_trash = lambda p: os.rename(p, base / "Trash" / pathlib.Path(p).name)
from project import Project
core = aligner_core.FocalPointAlignerCore(Project(base / "work").core_config("archive", 40, 30))
def count(event, args):
    global n
    if event in ("os.rename", "os.remove", "os.rmdir", "os.mkdir", "shutil.copyfile") or (
            event == "open" and args[1] and set(str(args[1])) & set("wax+")):
        n += 1
        if n == stop:
            os._exit(9)     # nothing is tidied up, as with kill -9
sys.addaudithook(count)
core.export_in_place()
print(n)
"""


def _run(base, stop):
    return subprocess.run([sys.executable, "-B", "-c", _RUN, str(Path(aligner_core.__file__).parent), str(base), str(stop)],
                          capture_output=True, text=True)


def _tree(base):
    """Every file under ``base`` with its content; JSON without times. Not the cache, nor a save's temp file."""
    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if k not in ("written_at", "in_place_exported", "timestamp", "added", "path")
                    and not k.startswith("source_folder")}
        return [clean(v) for v in x] if isinstance(x, list) else x
    out = {}
    for f in base.rglob("*"):
        if ".fpa_cache" in f.parts or f.name.startswith(".focal_points.json.tmp") or f.is_dir() and not f.is_symlink():
            continue
        out[f.relative_to(base).as_posix()] = "link" if f.is_symlink() else \
            json.dumps(clean(json.loads(f.read_text(encoding="utf-8")))) if f.suffix == ".json" else f.read_bytes()
    return out


def _stopped_set(base, second):
    """a.jpg and a.png (both become ``…_a``), a duplicate, a discarded one, tags, a hold, DepthSeg's keys."""
    folder = base / "archive"
    for i, name in enumerate(("a.jpg", "a.png", "b.jpg", "c.jpg", "d.jpg")):
        folder.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (80, 60 + i), (40 * i, 80, 120)).save(folder / name)
    (base / "Trash").mkdir()
    proj = Project(base / "work")
    proj.add_sources([folder])
    proj.set_mode("in_place")

    def open_set():
        return FocalPointAlignerCore(proj.core_config("archive", 40, 30))

    core = open_set()
    core.navigate_to(1)
    assert core.duplicate_current()[0]
    index = {f.name: i for i, f in enumerate(core.image_files)}
    core.focal_points = {index["a.jpg"]: (20, 20), index["b.jpg"]: (50, 30)}
    core.set_hold(index["c.jpg"], 30)
    core.navigate_to(index["d.jpg"])
    core.discard_current()
    core.save_focal_points()
    data = json.loads(core.json_path.read_text())
    core.json_path.write_text(json.dumps({**data, "_depthseg_focus": {"x": 1}}))
    core = open_set()
    for f in core.image_files:
        montage_tags.edit_tags(core.tag_folder(f), [f.name], add=["was_" + f.name.replace(".", "_")])
    core.set_alignment_mode("landscape")
    core.save_focal_points()
    if second:      # 0000_a.jpg and 0001_a.png become 0001_a.jpg and 0000_a.jpg
        with pytest.MonkeyPatch.context() as m:
            m.setattr(aligner_core, "move_to_trash", lambda p: Path(p).unlink())
            core.export_in_place()
        assert core.apply_arrange_order([1, 0, 2, 3, 4])
        core.focal_points = {0: (12, 11), 3: (20, 15)}
        core.save_focal_points()
    return folder, open_set


@pytest.mark.parametrize("second", [False, True])
def test_a_stopped_run_is_finished_or_undone_when_the_set_is_opened(tmp_path, second):
    """Killed before one of its file operations: opened again, the set is byte for byte what it was, or what it
    is after a run that was not stopped."""
    def fresh(n):
        base = tmp_path / str(n)
        _, open_set = _stopped_set(base, second)
        return base, open_set

    base, open_set = fresh(0)
    before = _tree(base)
    done = _run(base, 0)
    assert done.returncode == 0, done.stderr
    total, after = int(done.stdout), _tree(base)
    originals = {v for k, v in before.items() if k.startswith("archive/") and not k.endswith(".json")}

    def check(made):
        stop, (base, open_set) = made
        assert _run(base, stop).returncode == 9
        assert originals <= set(_tree(base).values()), stop
        return stop, base, open_set

    sets = [(stop, fresh(stop)) for stop in range(1 + second, total + 1, 3)]
    with ThreadPoolExecutor(8) as pool:
        stopped = list(pool.map(check, sets))
    ends = []
    with pytest.MonkeyPatch.context() as m:
        for stop, base, open_set in stopped:
            m.setattr(aligner_core, "move_to_trash", lambda p: Path(p).rename(base / "Trash" / Path(p).name))
            core = open_set()
            tree = _tree(base)
            assert tree in (before, after), stop
            ends.append(tree == after)
            assert not (base / "archive" / IN_PLACE_STAGING).exists()
            assert [f.name for f in core.image_files] == json.loads(core.json_path.read_text())["order"] or tree == before
    assert ends == sorted(ends) and not ends[0] and ends[-1]    # undone up to a point, finished from there


@pytest.fixture
def halfway(tmp_path, fake_trash, monkeypatch):
    """``stop(n)``: a set of four (focal points on img0 and img1) stopped at the nth original going to the Trash."""
    folder = tmp_path / "set"
    for i in range(4):
        _img(folder / f"img{i}.jpg", color=(40 * i, 80, 120))
    config = {"input_folder": str(folder), "target_width": 40, "target_height": 30, "export_mode": "in_place"}
    core = FocalPointAlignerCore(config)
    core.focal_points = {0: (20, 20), 1: (50, 30)}
    core.save_focal_points()
    trash = aligner_core.move_to_trash

    def stop(n):
        left = [n]

        def stopping(path):
            left[0] -= 1
            if left[0] == 0:
                raise KeyboardInterrupt
            trash(path)
        with pytest.raises(KeyboardInterrupt):
            core.export_in_place(trash=stopping)
        return folder, config, core
    return stop


DONE = ["0000_img0.jpg", "0001_img1.jpg", "0002_img2.jpg", "0003_img3.jpg"]


def _all_files(folder):
    return {str(f.relative_to(folder)): (f.read_bytes(), f.stat().st_mtime_ns) for f in folder.rglob("*") if f.is_file()}


def test_work_in_place_again_finishes_the_stopped_run_once(halfway, fake_trash):
    folder, config, core = halfway(2)
    report = core.export_in_place()
    assert (report["exported"], report["kept"], report["trashed"]) == (2, 2, 2)
    assert _media(folder) == DONE and core.focal_points == {}
    assert sorted(f.name for f in fake_trash.iterdir()) == ["img0.jpg", "img1.jpg"]
    assert "finished now" in core.session_snapshot()["external_merge"]["text"]


def test_files_moved_back_by_hand_and_new_ones_are_fine(halfway, fake_trash):
    """What the old message asked for (the folder itself was left), and a picture that Dropbox brought."""
    folder, config, _ = halfway(2)
    for f in (folder / IN_PLACE_STAGING).glob("*.jpg"):
        f.rename(folder / f.name)
    _img(folder / "new.jpg")
    core = FocalPointAlignerCore(config)
    assert [f.name for f in core.image_files] == [*DONE, "new.jpg"] and core.focal_points == {}
    assert sorted(f.name for f in fake_trash.iterdir()) == ["img0.jpg", "img1.jpg"]


@pytest.mark.parametrize("what", ["changed", "missing", "record"])
def test_nothing_is_touched_when_the_state_is_not_clear(halfway, what):
    folder, config, core = halfway(2)
    if what == "changed":
        _img(folder / "img1.jpg", color=(1, 2, 3))
    elif what == "missing":
        (folder / "img3.jpg").unlink()
    else:
        (folder / IN_PLACE_STAGING / ".run.json").write_text("{", encoding="utf-8")
    before = _all_files(folder)
    for again in (lambda: FocalPointAlignerCore(config), core.export_in_place):
        with pytest.raises(ValueError, match={"changed": "img1.jpg has changed", "missing": "img3.jpg is missing",
                                              "record": "did not finish"}[what]):
            again()
    assert _all_files(folder) == before


def test_a_run_of_another_window_or_computer_is_left_alone(halfway, monkeypatch):
    import in_place
    folder, config, core = halfway(1)
    before = _all_files(folder)
    with in_place.folder_lock(folder) as free:     # the process number says nothing: only a living run holds this
        assert free
        with pytest.raises(ValueError, match="still running"):
            FocalPointAlignerCore(config)
    with monkeypatch.context() as m:
        m.setattr(in_place, "computer", lambda: {"name": "PC", "id": "1"})
        for again in (lambda: FocalPointAlignerCore(config), core.export_in_place):
            with pytest.raises(ValueError, match="Open the set on"):
                again()
    assert _all_files(folder) == before
    assert [f.name for f in FocalPointAlignerCore(config).image_files] == DONE


def test_renders_of_another_computer_are_left_alone(archive, fake_trash):
    proj, folder = archive
    staging = folder / IN_PLACE_STAGING
    _img(staging / "0000_img0.jpg")
    (staging / in_place.MARKER).write_text('{"name": "elsewhere", "id": "1"}', encoding="utf-8")
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))      # nothing has changed: it can be opened
    with pytest.raises(RuntimeError, match="on elsewhere"):
        core.export_in_place()
    assert _media(staging) == ["0000_img0.jpg"] and len(_media(folder)) == 4


def test_a_full_disk_leaves_the_run_to_be_finished_later(halfway, monkeypatch):
    folder, config, core = halfway(1)
    real = Path.write_text

    def full(self, *a, **k):
        if "focal_points" in self.name:
            raise OSError(28, "No space left on device")
        return real(self, *a, **k)

    with monkeypatch.context() as m:
        m.setattr(Path, "write_text", full)
        with pytest.raises(ValueError, match="No space left"):
            FocalPointAlignerCore(config)
    core = FocalPointAlignerCore(config)
    assert [f.name for f in core.image_files] == DONE and core.focal_points == {}


@pytest.mark.skipif(sys.platform == "win32", reason="folders have no read-only mode there")
def test_a_read_only_folder_stays_as_it_is(halfway):
    folder, config, _ = halfway(2)
    before = _all_files(folder)
    for d in (folder, folder / IN_PLACE_STAGING):
        d.chmod(0o555)
    try:
        with pytest.raises(ValueError, match="could not be finished"):
            FocalPointAlignerCore(config)
    finally:
        for d in (folder, folder / IN_PLACE_STAGING):
            d.chmod(0o755)
    assert _all_files(folder) == before


def test_a_set_stopped_by_an_older_version_says_what_to_do(tmp_path):
    """0.8.1 left no record. With every file in its folder the set could not be opened: "No media files found"."""
    folder = tmp_path / "work" / "set"
    _img(folder / IN_PLACE_STAGING / "0000_a.jpg")
    proj = Project(tmp_path / "work")
    assert [(s["name"], s["media_count"]) for s in proj.list_sets()] == [("set", 1)]
    with pytest.raises(ValueError, match="move them back into the folder"):
        FocalPointAlignerCore(proj.core_config("set", 40, 30))
    assert _media(folder / IN_PLACE_STAGING) == ["0000_a.jpg"]


def test_tags_that_cannot_be_read_stop_the_run_before_it_starts(archive, fake_trash):
    proj, folder = archive
    (folder / "montage.json").write_text("{", encoding="utf-8")
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    with pytest.raises(RuntimeError, match="Nothing was changed"):
        core.export_in_place()
    assert _media(folder) == ["img0.jpg", "img1.jpg", "img2.jpg", "img3.jpg"]


@pytest.mark.parametrize("finished", [True, False])
def test_a_folder_dropbox_looks_into_is_removed_a_moment_later(archive, halfway, monkeypatch, finished):
    """Windows, in Dropbox: the run was finished, but its empty hidden folder stayed in the set."""
    import in_place
    if finished:
        folder, config, _ = halfway(2)
        staging = folder / IN_PLACE_STAGING
    else:
        proj, folder = archive
        config = proj.core_config("archive", 40, 30)
        staging = folder / IN_PLACE_STAGING
        _img(staging / "0000_img0.jpg")
        in_place.write_marker(staging)
    real, refused = type(folder).rmdir, []

    def rmdir(self):
        if self == staging and len(refused) < 2:
            refused.append(1)
            raise PermissionError(13, "in use")
        real(self)

    monkeypatch.setattr(type(folder), "rmdir", rmdir)
    note = FocalPointAlignerCore(config).external_merge["text"]
    assert len(refused) == 2 and not staging.exists()
    assert ("finished now" if finished else "as it was") in note


def test_renders_that_cannot_be_deleted_are_not_called_pictures(archive, fake_trash, monkeypatch):
    """Open in another program (Windows): the old message would have had them moved into the folder."""
    import in_place
    proj, folder = archive
    staging = folder / IN_PLACE_STAGING
    _img(staging / "0000_img0.jpg")
    (staging / in_place.MARKER).write_text("{}", encoding="utf-8")

    def locked(_):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(in_place, "throw_away", locked)
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    with pytest.raises(RuntimeError, match="no original was changed"):
        core.export_in_place()


# ---------------------------------------------------------------- stopped, and the folder is not as it was left

def _color(path):
    return Image.open(path).convert("RGB").getpixel((5, 5))


def _finish_anyway(folder):
    import in_place
    (folder / in_place.FINISH).mkdir()


def test_merge_leaves_a_stopped_set_alone(halfway, tmp_path):
    """With "delete sources" the pictures still in the run's own folder were deleted with it."""
    from batch import merge_folders
    folder, config, _ = halfway(2)
    before = _all_files(folder)
    report = merge_folders([folder], tmp_path / "all", delete_sources=True)
    assert report["merged_count"] == 0 and not report["deleted"] and "open the set first" in report["warnings"][0]
    assert _all_files(folder) == before


def test_a_lost_record_does_not_make_originals_renders(halfway, monkeypatch):
    """Only the marker is left (Dropbox, a restored backup): the originals waiting there were deleted."""
    folder, config, core = halfway(1)
    real = aligner_core.replace_when_free

    def stop(src, dest):
        if Path(dest).name == "0000_img0.jpg":      # every picture is in the run's own folder now
            raise KeyboardInterrupt
        real(src, dest)
    with monkeypatch.context() as m:
        m.setattr(aligner_core, "replace_when_free", stop)
        with pytest.raises(KeyboardInterrupt):
            core.export_in_place()
    staging = folder / IN_PLACE_STAGING
    (staging / ".run.json").unlink()
    assert _media(staging) == DONE
    with pytest.raises(ValueError, match="move them back"):
        FocalPointAlignerCore(config)
    assert _media(staging) == DONE


def test_times_in_whole_seconds_are_the_same_files(halfway):
    """Dropbox brings a file with its time in whole seconds."""
    import os
    folder, config, _ = halfway(2)
    for f in folder.rglob("*.jpg"):
        t = f.stat().st_mtime_ns // 10**9 * 10**9
        os.utime(f, ns=(t, t))
    assert [f.name for f in FocalPointAlignerCore(config).image_files] == DONE


def test_another_computers_run_can_be_finished_here_when_asked(halfway, monkeypatch, fake_trash):
    """The other computer is gone: the set stayed shut for good."""
    import in_place
    folder, config, _ = halfway(2)
    with monkeypatch.context() as m:
        m.setattr(in_place, "computer", lambda: {"name": "PC", "id": "1"})
        with pytest.raises(ValueError, match=f'Open the set on.*wait until Dropbox.*"{in_place.FINISH}"'):
            FocalPointAlignerCore(config)
        _finish_anyway(folder)
        core = FocalPointAlignerCore(config)
    assert [f.name for f in core.image_files] == DONE and not (folder / in_place.FINISH).exists()
    assert sorted(f.name for f in fake_trash.iterdir()) == ["img0.jpg", "img1.jpg"]


def test_a_run_taken_over_before_its_files_have_come_asks_again(halfway, monkeypatch):
    """Going on would have deleted the record, on the other computer too."""
    import in_place
    folder, config, _ = halfway(2)
    (folder / "img3.jpg").rename(folder.parent / "still in Dropbox.jpg")
    with monkeypatch.context() as m:
        m.setattr(in_place, "computer", lambda: {"name": "PC", "id": "1"})
        _finish_anyway(folder)
        with pytest.raises(ValueError, match="img3.jpg is missing.*wait until Dropbox"):
            FocalPointAlignerCore(config)
        assert (folder / IN_PLACE_STAGING / ".run.json").exists() and not (folder / in_place.FINISH).exists()
        (folder.parent / "still in Dropbox.jpg").rename(folder / "img3.jpg")
        assert [f.name for f in FocalPointAlignerCore(config).image_files] == DONE


def test_this_computer_is_known_by_more_than_its_name(monkeypatch):
    """A Mac gets another name, and another network address, in the next network."""
    import socket
    import uuid
    import in_place
    was = in_place.computer()
    monkeypatch.setattr(socket, "gethostname", lambda: "somewhere-else.local")
    monkeypatch.setattr(uuid, "getnode", lambda: 1)
    assert was["id"] and in_place.other_computer(was) is None
    assert in_place.other_computer({**was, "id": "1"}) == was["name"]


def test_going_on_without_a_missing_and_with_a_changed_picture(halfway, fake_trash):
    folder, config, core = halfway(2)
    montage_tags.edit_tags(folder, ["img2.jpg"], add=["two"])
    montage_tags.edit_tags(folder, ["img3.jpg"], add=["three"])
    (folder / "img2.jpg").unlink()
    _img(folder / "img3.jpg", color=(1, 200, 3))
    with pytest.raises(ValueError, match='img2.jpg is missing.*without the missing ones.*empty folder named'):
        FocalPointAlignerCore(config)
    _finish_anyway(folder)
    core = FocalPointAlignerCore(config)
    assert [f.name for f in core.image_files] == ["0000_img0.jpg", "0001_img1.jpg", "0003_img3.jpg"]
    assert _color(folder / "0003_img3.jpg")[1] > 150
    assert montage_tags.folder_tags(folder, ["0003_img3.jpg", "img2.jpg"])["files"] == {"0003_img3.jpg": ["three"], "img2.jpg": ["two"]}
    assert not (folder / IN_PLACE_STAGING).exists() and core.export_in_place()["exported"] == 0


def test_tags_of_a_run_moved_back_by_hand_do_not_land_on_other_pictures(halfway, monkeypatch):
    folder, config, core = halfway(1)
    for i in range(4):
        montage_tags.edit_tags(folder, [f"img{i}.jpg"], add=[f"t{i}"])
    park = montage_tags.park_keys

    def stop(*args):
        park(*args)
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(montage_tags, "park_keys", stop)
        with pytest.raises(KeyboardInterrupt):
            core.export_in_place()
    shutil.rmtree(folder / IN_PLACE_STAGING)        # (nothing but the record was left in it)
    core = FocalPointAlignerCore(config)
    assert core.apply_arrange_order([3, 2, 1, 0])
    core.export_in_place()
    tags = montage_tags.folder_tags(folder, [f.name for f in core.image_files])["files"]
    assert [tags[f.name] for f in core.image_files] == [["t3"], ["t2"], ["t1"], ["t0"]]
    assert [round(_color(f)[0] / 40) for f in core.image_files] == [3, 2, 1, 0]


def test_a_picture_added_in_another_window_keeps_its_focal_point(halfway):
    folder, config, _ = halfway(1)
    _img(folder / "new.jpg")
    data = json.loads((folder / "focal_points.json").read_text())
    data["new.jpg"] = {"focal_x": 7, "focal_y": 8}
    (folder / "focal_points.json").write_text(json.dumps(data))
    core = FocalPointAlignerCore(config)
    assert [f.name for f in core.image_files] == [*DONE, "new.jpg"] and core.focal_points == {4: (7, 8)}


def test_a_name_that_was_taken_and_is_free_again(halfway, monkeypatch):
    """0002_img2.jpg was another picture's, so img2 became 0002_img2_2.jpg; then that one was deleted."""
    import in_place
    folder, config, core = halfway(1)
    _img(folder / "0002_img2.jpg", color=(9, 9, 9))
    write = in_place.write_record

    def stop(staging, record):
        if "final" in record:
            raise KeyboardInterrupt
        write(staging, record)
    with monkeypatch.context() as m:
        m.setattr(in_place, "write_record", stop)
        with pytest.raises(KeyboardInterrupt):
            FocalPointAlignerCore(config)
    (folder / "0002_img2.jpg").unlink()
    core = FocalPointAlignerCore(config)
    assert [f.name for f in core.image_files] == DONE


def test_two_pictures_with_the_same_size_and_time_that_swap_names(tmp_path, monkeypatch):
    """a.jpg and a.png were exported as 0000_a.jpg and 0001_a.jpg; one replaced the other."""
    import os
    folder = tmp_path / "set"
    for name, color in (("0000_a.jpg", (250, 0, 0)), ("0001_a.jpg", (0, 0, 250))):
        _img(folder / name, color=color)
        with open(folder / name, "ab") as f:
            f.write(b"\0" * (5000 - f.tell()))
        os.utime(folder / name, (1_700_000_000, 1_700_000_000))
    (folder / "focal_points.json").write_text(json.dumps({
        "_meta": {"version": aligner_core.JSON_VERSION, "in_place_exported": "2026-12-01T10:00:00"}, "order": ["0001_a.jpg", "0000_a.jpg"],
        "original_names": {"0000_a.jpg": "a.jpg", "0001_a.jpg": "a.png"}}))
    config = {"input_folder": str(folder), "target_width": 40, "target_height": 30, "export_mode": "in_place"}
    core = FocalPointAlignerCore(config)
    assert [f.name for f in core.image_files] == ["0001_a.jpg", "0000_a.jpg"]
    real = aligner_core.replace_when_free

    def stop(src, dest):
        if Path(src).parent.name == IN_PLACE_STAGING and Path(dest).name == "0001_a.jpg":
            raise KeyboardInterrupt         # the first one is in its place, the second one still waits
        real(src, dest)
    with monkeypatch.context() as m:
        m.setattr(aligner_core, "replace_when_free", stop)
        with pytest.raises(KeyboardInterrupt):
            core.export_in_place()
    core = FocalPointAlignerCore(config)
    assert [f.name for f in core.image_files] == ["0000_a.jpg", "0001_a.jpg"]
    assert _color(folder / "0000_a.jpg")[2] > 200 and _color(folder / "0001_a.jpg")[0] > 200


def test_a_duplicate_whose_render_is_gone_is_not_replaced_by_its_link(archive, fake_trash):
    """The link would lead to an original that is in the Trash."""
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    assert core.duplicate_current()[0]
    core.focal_points = {0: (20, 20), 1: (20, 20)}
    core.save_focal_points()

    def stop(path):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        core.export_in_place(trash=stop)
    (folder / IN_PLACE_STAGING / "0001_img0__dup.jpg").unlink()
    if not core.image_files[1].is_symlink():   # Windows without the right to make links: a copy, a picture of its own
        done = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
        assert [f.name for f in done.image_files][:2] == ["0000_img0.jpg", "0001_img0__dup.jpg"]
        assert _color(folder / "0001_img0__dup.jpg") == _color(fake_trash / "img0.jpg")
        assert not (folder / IN_PLACE_STAGING).exists()
        return
    with pytest.raises(ValueError, match="img0__dup.jpg is missing"):
        FocalPointAlignerCore(proj.core_config("archive", 40, 30))


def test_a_changed_render_is_not_written_over_by_its_original(halfway, fake_trash):
    folder, config, _ = halfway(1)
    _img(folder / IN_PLACE_STAGING / "0001_img1.jpg", color=(1, 200, 3))
    with pytest.raises(ValueError, match="0001_img1.jpg has changed"):
        FocalPointAlignerCore(config)
    _finish_anyway(folder)
    assert [f.name for f in FocalPointAlignerCore(config).image_files] == DONE
    assert _color(folder / "0001_img1.jpg")[1] > 150 and (fake_trash / "img1.jpg").exists()


def test_damaged_tags_after_the_stop_say_what_to_do(halfway):
    folder, config, _ = halfway(1)
    (folder / "montage.json").write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="montage.json.*move it out of the folder"):
        FocalPointAlignerCore(config)
    (folder / "montage.json").unlink()
    assert [f.name for f in FocalPointAlignerCore(config).image_files] == DONE


def test_a_record_in_use_is_not_a_damaged_one(halfway, monkeypatch):
    """The old message had the person move the files back by hand, which costs tags and order."""
    import in_place
    folder, config, _ = halfway(2)

    def busy(_):
        raise PermissionError(13, "in use")
    with monkeypatch.context() as m:
        m.setattr(in_place, "read_when_free", busy)
        with pytest.raises(ValueError, match="cannot be read now.*again in a moment"):
            FocalPointAlignerCore(config)
    assert [f.name for f in FocalPointAlignerCore(config).image_files] == DONE
