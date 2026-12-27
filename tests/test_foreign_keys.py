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
