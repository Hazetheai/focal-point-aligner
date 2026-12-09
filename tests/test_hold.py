"""Per-still hold length (hold_frames, frames at 60 fps) for sequence playback."""
from __future__ import annotations

import json

import numpy as np
from PIL import Image

from aligner_core import FocalPointAlignerCore, normalize_hold


def _folder(tmp_path, n=3):
    src = tmp_path / "src"
    src.mkdir()
    for i in range(n):
        Image.fromarray(np.full((60, 80, 3), 40 * i, np.uint8)).save(src / f"{'abc'[i]}.jpg")
    return src


def _core(src):
    return FocalPointAlignerCore({"input_folder": str(src), "target_width": 32, "target_height": 18})


def test_normalize_hold():
    assert normalize_hold(None) is None and normalize_hold("x") is None
    assert normalize_hold(0) == 1 and normalize_hold(12.4) == 12 and normalize_hold(10_000) == 600


def test_hold_persists_without_touching_framing(tmp_path):
    src = _folder(tmp_path)
    core = _core(src)
    core.set_default_framing("place")
    core.set_hold(1, 18)
    saved = json.loads((src / "focal_points.json").read_text())
    assert saved["b.jpg"]["hold_frames"] == 18
    assert "framing" not in saved["b.jpg"]  # follows the set default, not pinned
    again = _core(src)
    assert again.hold_of(1) == 18 and again.hold_of(0) is None
    assert again.framing_for(1)["framing"] == "place"
    again.set_hold(1, None)
    assert "b.jpg" not in json.loads((src / "focal_points.json").read_text())


def test_hold_follows_the_file(tmp_path):
    src = _folder(tmp_path)
    core = _core(src)
    core.set_hold(0, 6)
    assert core.apply_arrange_order([2, 1, 0])
    assert core.hold_of(2) == 6 and core.hold_of(0) is None
    snap = core.session_snapshot()
    assert [im["hold_frames"] for im in snap["images"]] == [None, None, 6]


def test_framing_endpoint_sets_and_clears_hold(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    src = _folder(tmp_path, 1)
    client = TestClient(api_app.app)
    r = client.post("/session", json={"input_folder": str(src), "output_folder": str(tmp_path / "out"),
                                      "target_width": 32, "target_height": 18})
    assert r.status_code == 200, r.text
    r = client.post("/framing", json={"index": 0, "hold_frames": 24})
    img = r.json()["images"][0]
    assert img["hold_frames"] == 24 and img["focal"] is None and img["framing"] == "fill"
    r = client.post("/framing", json={"index": 0, "clear_hold": True})
    assert r.json()["images"][0]["hold_frames"] is None


def test_export_record_carries_hold(tmp_path):
    src = _folder(tmp_path, 2)
    core = _core(src)
    for i in range(2):
        core.navigate_to(i)
        core.set_focal_point(40, 30)
        core.confirm_and_save()
    core.set_hold(1, 30)
    out = tmp_path / "out"
    core.export_aligned(str(out))
    rec = json.loads((out / "fpa_export.json").read_text())
    assert [f.get("hold_frames") for f in rec["files"]] == [None, 30]
