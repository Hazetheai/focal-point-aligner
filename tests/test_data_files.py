"""DepthSeg's data movies (manifest role data, montage.json skip) stay out of an opened folder."""

import json
import shutil

from tests.test_core_io import _make_images
from aligner_core import FocalPointAlignerCore
from data_files import data_file_filter


def _results(tmp_path):
    top = tmp_path / "Poly_Tunnels_3"
    td = top / "touchdesigner"
    _make_images(td, 1, size=(320, 180))
    shutil.copy(td / "image0000.jpg", td / "video.mp4")
    for name in ("distance.mp4", "velocity_hi.mp4", "depth.mp4"):
        (td / name).write_bytes(b"\0" * 16)
    (top / "depthseg_manifest.json").write_text(json.dumps({
        "format": "depthseg.manifest", "version": 1,
        "assets": [
            {"path": "touchdesigner/video.mp4", "role": "picture"},
            {"path": "touchdesigner/depth.mp4", "role": "picture"},
            {"path": "touchdesigner/distance.mp4", "role": "data"},
            {"path": "touchdesigner/velocity/vel_######.exr", "role": "data"},
        ],
    }))
    (td / "montage.json").write_text(json.dumps({"skip": ["velocity_hi.mp4"]}))
    return td


def test_filter_reads_manifest_roles_and_sidecar_skip(tmp_path):
    is_data = data_file_filter(_results(tmp_path))
    assert is_data("distance.mp4")
    assert is_data("velocity_hi.mp4")
    assert not is_data("video.mp4")
    assert not is_data("depth.mp4")


def test_plain_folder_has_no_data_files(tmp_path):
    _make_images(tmp_path / "plain", 1)
    assert not data_file_filter(tmp_path / "plain")("image0000.jpg")


def test_open_folder_leaves_data_movies_out(tmp_path):
    td = _results(tmp_path)
    core = FocalPointAlignerCore({
        "input_folder": str(td), "output_folder": str(tmp_path / "out"),
        "target_width": 320, "target_height": 180,
    })
    names = {f.name for f in core._discover_media()}
    assert "distance.mp4" not in names
    assert "velocity_hi.mp4" not in names
    assert "image0000.jpg" in names
