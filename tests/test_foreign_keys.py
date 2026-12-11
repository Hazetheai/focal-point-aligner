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
