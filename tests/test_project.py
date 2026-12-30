"""Working directory: sets from anywhere, outputs and focal data in the workdir, originals untouched."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from aligner_core import FocalPointAlignerCore
from project import Project


def _img(path: Path, color=(200, 40, 40), size=(80, 60)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG")


def _tree_digest(root: Path) -> dict:
    """Every file under root (incl. symlinks / hidden) -> sha1, so any write shows up."""
    out = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            out[rel] = "link"
        elif p.is_file():
            out[rel] = hashlib.sha1(p.read_bytes()).hexdigest()
        else:
            out[rel] = "dir"
    return out


@pytest.fixture
def sources(tmp_path):
    a = tmp_path / "elsewhere" / "shoot"
    for i in range(4):
        _img(a / f"img{i}.jpg", color=(40 * i, 80, 120))
    root = tmp_path / "elsewhere" / "trip"
    _img(root / "day1" / "x.jpg")
    _img(root / "day2" / "y.jpg")
    other = tmp_path / "another" / "shoot"   # same folder name as `a`
    _img(other / "z.jpg")
    return a, root, other


def test_add_sources_names_and_expand(tmp_path, sources):
    a, root, other = sources
    proj = Project(tmp_path / "work")
    assert proj.add_sources([a]) == ["shoot"]
    # Folder without loose media but with media subfolders adds each subfolder.
    assert proj.add_sources([root]) == ["day1", "day2"]
    assert proj.add_sources([other]) == ["shoot-2"]
    assert proj.add_sources([a]) == []  # already known
    names = [s["name"] for s in proj.list_sets()]
    assert names == ["shoot", "day1", "day2", "shoot-2"]
    # Persisted
    again = Project(tmp_path / "work")
    assert [s["name"] for s in again.sets()] == names


def test_add_sources_with_an_empty_folder_among_them(tmp_path, sources):
    a, root, _ = sources
    empty = tmp_path / "empty"
    empty.mkdir()
    proj = Project(tmp_path / "work")
    assert proj.add_sources([a, empty, root, tmp_path / "gone"]) == ["shoot", "day1", "day2"]
    assert [str(empty) in proj.skipped[0], str(tmp_path / "gone") in proj.skipped[1]] == [True, True]
    again = Project(tmp_path / "work")   # saved, not only shown
    assert [s["name"] for s in again.sets()] == ["shoot", "day1", "day2"]
    with pytest.raises(ValueError, match="No photos or videos"):
        proj.add_sources([empty])
    assert again.remove_source("day2")
    assert "day2" not in [s["name"] for s in again.sets()]


def test_internal_folders_are_sets(tmp_path):
    work = tmp_path / "work"
    _img(work / "imported" / "a.jpg")
    _img(work / "imported_aligned" / "0000.jpg")
    _img(work / ".fpa" / "sets" / "x" / "media" / "q.jpg")
    proj = Project(work)
    sets = proj.list_sets()
    assert [s["name"] for s in sets] == ["imported"]
    assert sets[0]["external"] is False
    assert sets[0]["status"] == "exported"


def test_originals_untouched_through_a_session(tmp_path, sources):
    a, _, _ = sources
    before = _tree_digest(a)
    proj = Project(tmp_path / "work")
    proj.add_sources([a])
    core = FocalPointAlignerCore(proj.core_config("shoot", 40, 30))
    assert core.virtual_media

    core.navigate_to(0)
    core.set_focal_point(20, 20)
    core.confirm_and_save()
    core.navigate_to(1)
    ok, err = core.duplicate_current()
    assert ok, err
    dup_name = core.image_files[2].name
    assert dup_name == "img1__dup.jpg"
    core.navigate_to(3)
    discarded_name = core.image_files[3].name
    core.set_focal_point(30, 20, framing="place", place_x=0.3)
    core.discard_current()
    core.ensure_thumbnails()
    out = proj.output_dir("shoot")
    assert core.export_aligned(out, orientation="landscape") >= 1

    assert _tree_digest(a) == before, "source folder was modified"

    state = proj.state_dir("shoot")
    data = json.loads((state / "focal_points.json").read_text())
    assert data["_meta"]["source_folder"] == str(a.resolve())
    assert discarded_name in data["discarded"]
    assert data[discarded_name]["framing"] == "place"   # kept for Restore
    assert discarded_name not in data["order"]
    assert (state / "media" / dup_name).exists()
    assert list(out.glob("*.jpg"))

    # Reopen: duplicate kept, discarded still hidden, focal kept.
    again = FocalPointAlignerCore(proj.core_config("shoot", 40, 30))
    names = [f.name for f in again.image_files]
    assert dup_name in names and discarded_name not in names
    assert again.discarded_names() == [discarded_name]
    ok, err = again.restore_discarded(discarded_name)
    assert ok, err
    assert again.image_files[-1].name == discarded_name
    # Its focal and framing come back with it.
    restored = again.session_snapshot()["images"][-1]
    assert restored["focal"] is not None and restored["framing"] == "place"
    assert again.discarded_entries == {}
    assert _tree_digest(a) == before

    info = {s["name"]: s for s in proj.list_sets()}["shoot"]
    assert info["status"] == "exported"


def test_existing_focal_data_is_copied_not_moved(tmp_path, sources):
    a, _, _ = sources
    # Focal data written next to the media by an older version.
    (a / "focal_points.json").write_text(json.dumps({
        "_meta": {"version": "2.0", "target_width": 40, "target_height": 30},
        "img0.jpg": {"focal_x": 11, "focal_y": 22, "original_width": 80,
                     "original_height": 60, "crop_scale": 1.0},
    }))
    original_json = (a / "focal_points.json").read_bytes()

    proj = Project(tmp_path / "work")
    proj.add_sources([a])
    info = proj.list_sets()[0]
    assert info["focal_count"] == 1 and info["status"] == "in_progress"
    core = FocalPointAlignerCore(proj.core_config("shoot", 40, 30))
    fx, fy = core.focal_points[0]
    assert (round(fx), round(fy)) == (11, 22)
    core.set_focal_point(30, 30)
    core.confirm_and_save()
    assert (a / "focal_points.json").read_bytes() == original_json


def test_api_workdir_flow(tmp_path, sources, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    a, root, _ = sources
    client = TestClient(api_app.app)
    r = client.post("/workdir/open", json={"path": str(tmp_path / "work")})
    assert r.status_code == 200, r.text
    r = client.post("/workdir/add", json={"paths": [str(a), str(root)]})
    assert r.json()["added"] == ["shoot", "day1", "day2"]
    r = client.post("/workdir/next", json={"reset": True})
    assert r.json()["set"] == "shoot"
    assert r.json()["session"]["virtual_media"] is True
    r = client.post("/workdir/next", json={})
    assert r.json()["set"] == "day1"
    r = client.post("/workdir/open-set", json={"name": "day2"})
    assert r.json()["set"] == "day2"
    prefs = json.loads((tmp_path / "prefs.json").read_text())
    assert prefs["recent_workdirs"][0] == str((tmp_path / "work").resolve())


def _names(proj):
    return [(s["name"], Path(s["source"]).parent.name) for s in proj.sets()]


def _with_focal(proj, name, x=5):
    core = FocalPointAlignerCore(proj.core_config(name, 40, 30))
    core.focal_points[0] = (x, x)
    core.save_focal_points()


def _focal(proj, name):
    return FocalPointAlignerCore(proj.core_config(name, 40, 30)).focal_points


def test_folders_added_in_two_windows_are_all_kept(tmp_path):
    """A second window, or the other computer through Dropbox: the last one to save dropped the
    folders the first had added."""
    for k in "abc":
        _img(tmp_path / "x" / k / "1.jpg")
    first = Project(tmp_path / "work")
    first.add_sources([tmp_path / "x" / "c"])
    second = Project(tmp_path / "work")
    first.add_sources([tmp_path / "x" / "a"])
    second.remove_source("c")
    second.add_sources([tmp_path / "x" / "b"])
    first.set_mode("in_place")
    now = Project(tmp_path / "work")
    assert sorted(s["name"] for s in now.sources) == ["a", "b"]
    assert now.mode == "in_place"


def test_a_project_file_that_cannot_be_read_is_not_replaced_by_an_empty_one(tmp_path, monkeypatch):
    import project

    _img(tmp_path / "x" / "a" / "1.jpg")
    _img(tmp_path / "x" / "b" / "1.jpg")
    proj = Project(tmp_path / "work")
    proj.add_sources([tmp_path / "x" / "a"])
    with monkeypatch.context() as m:
        def offline(path):
            raise TimeoutError(60, "Operation timed out")
        m.setattr(project, "read_when_free", offline)
        with pytest.raises(ValueError, match="cannot be read now"):
            Project(tmp_path / "work")
    half = proj.path.read_bytes()[:60]
    proj.path.write_bytes(half)                       # half synced
    proj.add_sources([tmp_path / "x" / "b"])          # an open window writes what it has
    assert [s["name"] for s in Project(tmp_path / "work").sources] == ["a", "b"]
    assert [p.read_bytes() for p in proj.workdir.glob("*.damaged-*")] == [half]


def test_a_new_folder_does_not_take_an_added_sets_focal_points(tmp_path):
    """A merge or URL import named like an added folder: the added one lost its focal points and exports."""
    _img(tmp_path / "x" / "cats" / "1.jpg")
    _img(tmp_path / "x" / "dogs" / "1.jpg")
    proj = Project(tmp_path / "work")
    proj.add_sources([tmp_path / "x" / "cats", tmp_path / "x" / "dogs"])
    _with_focal(proj, "cats")
    proj.merge(["dogs"], "cats")
    assert _names(proj) == [("cats-2", "work"), ("cats", "x"), ("dogs", "x")]
    assert _focal(proj, "cats") == {0: (5, 5)}
    assert _focal(proj, "cats-2") == {}


def test_two_folders_with_one_name_never_share_focal_points(tmp_path):
    """"Berlin" and "berlin" are one folder on a Mac and on Windows; and a name that was removed from
    the list still has the old folder's focal points."""
    _img(tmp_path / "x" / "Berlin" / "1.jpg")
    _img(tmp_path / "y" / "berlin" / "1.jpg")
    _img(tmp_path / "z" / "Berlin" / "1.jpg")
    proj = Project(tmp_path / "work")
    assert proj.add_sources([tmp_path / "x" / "Berlin", tmp_path / "y" / "berlin"]) == ["Berlin", "berlin-2"]
    _with_focal(proj, "Berlin")
    proj.remove_source("Berlin")
    assert proj.add_sources([tmp_path / "z" / "Berlin"]) == ["Berlin-3"]
    assert _focal(proj, "Berlin-3") == {}
    # The same folder again, or moved somewhere else: its focal points are still there.
    assert proj.add_sources([tmp_path / "x" / "Berlin"]) == ["Berlin"]
    assert _focal(proj, "Berlin") == {0: (5, 5)}
    proj.remove_source("Berlin")
    (tmp_path / "x" / "Berlin").rename(tmp_path / "Berlin")
    assert proj.add_sources([tmp_path / "Berlin"]) == ["Berlin"]
    assert _focal(proj, "Berlin") == {0: (5, 5)}


def test_a_working_directory_from_081_keeps_its_focal_points_when_names_clash(tmp_path):
    """Up to 0.8.1 the folder in the working directory had the name and the added one "-2": each still
    finds the focal points saved for it."""
    _img(tmp_path / "x" / "cats" / "1.jpg")
    _img(tmp_path / "work" / "cats" / "1.jpg")
    proj = Project(tmp_path / "work")
    proj.sources = [{"name": "cats", "path": str(tmp_path / "x" / "cats")}]
    proj.save()
    for name, folder, x in (("cats", tmp_path / "work" / "cats", 11), ("cats-2", tmp_path / "x" / "cats", 22)):
        core = FocalPointAlignerCore({"input_folder": str(folder), "state_folder": str(proj.state_dir(name)),
                                      "output_folder": str(proj.output_dir(name))})
        core.focal_points[0] = (x, x)
        core.save_focal_points()
    proj = Project(tmp_path / "work")
    assert _names(proj) == [("cats", "work"), ("cats-2", "x")]
    assert (_focal(proj, "cats"), _focal(proj, "cats-2")) == ({0: (11, 11)}, {0: (22, 22)})


def test_fix_extensions_leaves_an_added_set_of_the_same_name_alone(tmp_path):
    _img(tmp_path / "x" / "cats" / "1.jpg")
    proj = Project(tmp_path / "work")
    proj.add_sources([tmp_path / "x" / "cats"])
    _with_focal(proj, "cats")
    (tmp_path / "work" / "cats").mkdir()
    Image.new("RGB", (80, 60)).save(tmp_path / "work" / "cats" / "1.jpg", format="PNG")
    _with_focal(proj, "cats-2", x=9)
    assert proj.fix_extensions()["renamed"] == 1
    assert (_focal(proj, "cats"), _focal(proj, "cats-2")) == ({0: (5, 5)}, {0: (9, 9)})


def test_a_merge_says_what_only_the_app_has_and_it_left_out(tmp_path):
    """Runs, duplicates and stills are in .fpa/sets/<set>/media: a merge of the originals went without them, silently."""
    for name in ("Küche", "plain"):
        for i in range(2):
            _img(tmp_path / "work" / name / f"{i}.jpg")
    proj = Project(tmp_path / "work")
    core = FocalPointAlignerCore(proj.core_config("Küche", 40, 30))
    for _ in range(7):
        core.current_idx = 0
        assert core.duplicate_current() == (True, None)
    core.current_idx = [f.name for f in core.image_files].index("0__dup7.jpg")
    core.discard_current()                            # not wanted: nothing to say about it

    report = proj.merge(["plain", "Küche"], "both", use_aligned=False)
    assert report["merged_count"] == 4 and len(report["warnings"]) == 1
    said = report["warnings"][0]
    assert said.startswith("6 files made in the app") and "Küche (6): 0__dup.jpg, 0__dup2.jpg, 0__dup3.jpg, 0__dup4.jpg, 0__dup5.jpg and 1 more" in said
    assert "plain" not in said
    assert len(list((proj.state_dir("Küche") / "media").iterdir())) == 7   # nothing is taken from the set

    assert proj.merge(["plain"], "alone", use_aligned=False)["warnings"] == []
    core.focal_points = {i: (5, 5) for i in range(len(core.image_files))}
    core.completed = set(core.focal_points)
    core.save_focal_points()
    core.export_aligned(proj.output_dir("Küche"))
    whole = proj.merge(["Küche"], "exports")          # the exports have them all
    assert whole["merged_count"] == 8 and whole["warnings"] == []
    core.current_idx = 0
    assert core.duplicate_current() == (True, None)   # made after the export: not in there
    late = core.image_files[1].name
    said = proj.merge(["Küche"], "later")["warnings"]
    assert len(said) == 1 and said[0].startswith("1 file made") and said[0].endswith(f"Küche (1): {late}")
