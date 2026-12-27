"""focal_points.json written by another tool (DepthSeg's Keep a spot centred) keeps that tool's keys on save."""

import json

from tests.test_core_io import _make_images
from aligner_core import FocalPointAlignerCore


def test_save_keeps_other_tools_keys(tmp_path):
    img_dir = tmp_path / "pkg"
    _make_images(img_dir, 2, size=(640, 360))
    focus = {"point": [1.0, 2.0, 3.0], "hidden": [[10, 20]]}
    (img_dir / "focal_points.json").write_text(json.dumps({
        "_meta": {"version": "2.0", "target_width": 640, "target_height": 360,
                  "written_by": "DepthSeg Studio 0.12.0"},
        "_depthseg_focus": focus,
        "image0000.jpg": {"focal_x": 100, "focal_y": 50, "crop_scale": 1.0, "depthseg_track": "spot1"},
    }))
    core = FocalPointAlignerCore({
        "input_folder": str(img_dir), "output_folder": str(tmp_path / "out"),
        "target_width": 640, "target_height": 360,
    })
    core.focal_points[1] = (200, 100)
    core.save_focal_points()

    data = json.loads((img_dir / "focal_points.json").read_text())
    assert data["_depthseg_focus"] == focus
    # written_by names the last writer (0.6.2): now this app.
    assert data["_meta"]["written_by"].startswith("Focal Point Aligner ")
    assert data["_meta"]["version"] == "2.0"
    assert data["image0000.jpg"]["depthseg_track"] == "spot1"
    assert data["image0000.jpg"]["focal_x"] == 100
    assert data["image0001.jpg"]["focal_x"] == 200


def _core(img_dir, tmp_path):
    return FocalPointAlignerCore({
        "input_folder": str(img_dir), "output_folder": str(tmp_path / "out"),
        "target_width": 640, "target_height": 360,
    })


def test_one_damaged_value_does_not_lose_the_other_entries(tmp_path):
    img_dir = tmp_path / "set"
    _make_images(img_dir, 4, size=(640, 360))
    (img_dir / "focal_points.json").write_text(json.dumps({
        "_meta": {"version": "2.0"},
        "discarded": None,
        "image0000.jpg": {"focal_x": 10, "focal_y": 20, "in_frame": None, "note": "mine"},
        "image0001.jpg": {"focal_x": None, "focal_y": None},
        "image0002.jpg": [None, None],
        "image0003.jpg": {"focal_x": 30, "focal_y": 40},
    }))
    core = _core(img_dir, tmp_path)
    assert core.focal_points == {0: (10, 20), 3: (30, 40)}
    core.save_focal_points()
    data = json.loads((img_dir / "focal_points.json").read_text())
    assert data["image0000.jpg"]["note"] == "mine"
    assert data["image0003.jpg"]["focal_x"] == 30


def test_a_file_that_could_not_be_taken_in_is_merged_not_overwritten(tmp_path, monkeypatch):
    """Whatever stops the load: the next save must not write a session that started empty over it."""
    img_dir = tmp_path / "set"
    _make_images(img_dir, 2, size=(640, 360))
    path = img_dir / "focal_points.json"
    path.write_text(json.dumps({"_meta": {"version": "2.0"}, "image0000.jpg": {"focal_x": 10, "focal_y": 20},
                                "image0001.jpg": {"focal_x": 30, "focal_y": 40}}))
    with monkeypatch.context() as m:
        m.setattr(FocalPointAlignerCore, "_apply_saved_entry", lambda *a: 1 / 0)
        core = _core(img_dir, tmp_path)
    assert core.focal_points == {}
    core.save_focal_points()
    data = json.loads(path.read_text())
    assert (data["image0000.jpg"]["focal_x"], data["image0001.jpg"]["focal_x"]) == (10, 30)
    assert core.focal_points == {0: (10, 20), 1: (30, 40)}


def test_files_not_there_yet_keep_their_focal_points_and_places(tmp_path):
    """Dropbox brings focal_points.json before the pictures: working on the set meanwhile must not
    lose the focal points, order and slots of the ones still to come."""
    img_dir, away = tmp_path / "set", tmp_path / "away"
    _make_images(img_dir, 6, size=(640, 360))
    away.mkdir()
    core = _core(img_dir, tmp_path)
    core.focal_points = {i: (100 + i, 50) for i in range(6)}
    core.save_arrangement_slot("1", names=[f.name for f in core.image_files][::-1])
    core.apply_arrange_order([5, 3, 1, 0, 2, 4])
    core.navigate_to(5)
    core.save_focal_points()
    order = [f.name for f in core.image_files]
    slots = dict(core.arrangements)
    for name in ("image0003.jpg", "image0001.jpg", "image0005.jpg"):
        (img_dir / name).rename(away / name)

    core = _core(img_dir, tmp_path)
    assert core.current_idx == 2
    core.focal_points[0] = (7, 7)                       # image0000
    core.save_focal_points()
    data = json.loads((img_dir / "focal_points.json").read_text())
    assert data["order"] == ["image0000.jpg", "image0002.jpg", "image0004.jpg"], "only files that are there"

    (away / "image0001.jpg").rename(img_dir / "image0001.jpg")
    core = _core(img_dir, tmp_path)                     # one more has arrived
    core.save_focal_points()
    for f in list(away.iterdir()):
        f.rename(img_dir / f.name)
    core = _core(img_dir, tmp_path)
    assert [f.name for f in core.image_files] == order
    assert core.arrangements == slots
    assert core.focal_points == {i: ((7, 7) if n == "image0000.jpg" else (100 + int(n[8]), 50))
                                 for i, n in enumerate(order)}
    core.save_focal_points()
    assert "_absent" not in json.loads((img_dir / "focal_points.json").read_text())
