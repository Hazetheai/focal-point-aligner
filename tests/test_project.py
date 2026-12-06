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
