"""Place framing: the focal is an anchor placed on a transparent canvas."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from aligner_core import (
    FocalPointAlignerCore,
    compute_crop_frame,
    compute_place_rect,
    interpolate_place_from_keyframes,
    normalize_trim,
    place_preset_crop_scale,
    place_scale,
    render_aligned,
    render_framed,
    render_placed,
)

ROOT = Path(__file__).resolve().parent.parent


def _gradient(w=400, h=300):
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[:, :, 0] = np.linspace(0, 255, w, dtype=np.uint8)[None, :]
    img[:, :, 1] = np.linspace(0, 255, h, dtype=np.uint8)[:, None]
    img[:, :, 2] = 180
    return img


@pytest.mark.parametrize("cs", [0.5, 1.0, 2.0, 4.0])
def test_centered_place_rect_is_the_fill_overlay_frame(cs):
    x, y, w, h = compute_place_rect(150, 120, 400, 300, 160, 90, cs)
    fx, fy, fw, fh = compute_crop_frame(150, 120, 400, 300, 160, 90, crop_scale=cs)
    assert abs(x - fx) <= 1 and abs(y - fy) <= 1 and abs(w - fw) <= 1 and abs(h - fh) <= 1


def test_focal_lands_at_place_position():
    img = np.zeros((300, 400, 3), dtype=np.uint8)
    img[148:153, 198:203] = (255, 255, 255)   # bright dot at the focal (200, 150)
    out = render_placed(img, (200, 150), 640, 360, crop_scale=1.0, place_x=0.25, place_y=0.75)
    ys, xs = np.nonzero(out[:, :, 0] > 200)
    assert abs(xs.mean() - 0.25 * 640) <= 1.5
    assert abs(ys.mean() - 0.75 * 360) <= 1.5


def test_fit_preset_puts_whole_image_inside_with_transparent_bars():
    img = _gradient(400, 300)  # 4:3 on a 16:9 canvas -> bars left and right
    cs = place_preset_crop_scale("fit", 400, 300, 640, 360)
    assert abs(place_scale(400, 300, 640, 360, cs) - 1.2) < 1e-6
    out = render_placed(img, (200, 150), 640, 360, crop_scale=cs)
    alpha = out[:, :, 3]
    assert alpha[:, :70].max() == 0 and alpha[:, -70:].max() == 0
    assert alpha[:, 90:550].min() == 255
    assert alpha[0, 320] == 255 and alpha[-1, 320] == 255   # full height covered


def test_small_image_keeps_aspect_and_size_at_1to1():
    img = _gradient(120, 60)
    cs = place_preset_crop_scale("1:1", 120, 60, 640, 360)
    out = render_placed(img, (60, 30), 640, 360, crop_scale=cs, place_x=0.5, place_y=0.5)
    ys, xs = np.nonzero(out[:, :, 3])
    assert xs.max() - xs.min() + 1 == 120
    assert ys.max() - ys.min() + 1 == 60


def test_trim_masks_outside_the_box():
    img = _gradient(400, 300)
    trim = normalize_trim([100, 50, 200, 100], 400, 300)
    out = render_placed(img, (200, 100), 400, 300, crop_scale=1.0, trim=trim)
    # 1:1 scale (source == canvas size), focal at center -> canvas == source shifted by (0, 50)
    ys, xs = np.nonzero(out[:, :, 3])
    assert (xs.min(), xs.max()) == (100, 299)
    assert (ys.min(), ys.max()) == (100, 199)
    assert normalize_trim([0, 0, 400, 300], 400, 300) is None
    assert normalize_trim([10, 10, 1, 1], 400, 300) is None


def test_offcanvas_placement_is_empty_not_an_error():
    img = _gradient()
    out = render_placed(img, (200, 150), 320, 180, crop_scale=8.0, place_x=-1.0, place_y=-1.0)
    assert out.shape == (180, 320, 4) and out[:, :, 3].max() == 0


def test_render_framed_fill_is_unchanged():
    img = _gradient()
    a, _ = render_aligned(img, (180, 120), 160, 90, crop_scale=1.5)
    b = render_framed(img, (180, 120), 160, 90, crop_scale=1.5, framing="fill")
    assert np.array_equal(a, b)


def test_place_keyframes_interpolate_with_ease():
    kfs = [
        {"frame": 0, "focal_x": 1, "focal_y": 1, "crop_scale": 1, "ease": "linear", "place_x": 0.2, "place_y": 0.5},
        {"frame": 10, "focal_x": 1, "focal_y": 1, "crop_scale": 1, "ease": "linear", "place_x": 0.8, "place_y": 0.5},
    ]
    assert interpolate_place_from_keyframes(kfs, 5) == pytest.approx((0.5, 0.5))
    assert interpolate_place_from_keyframes(kfs, -3) == pytest.approx((0.2, 0.5))
    assert interpolate_place_from_keyframes([], 5, (0.3, 0.4)) == (0.3, 0.4)


def test_core_export_writes_png_with_alpha_and_persists(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    Image.fromarray(_gradient(400, 300)[:, :, ::-1]).save(src / "a.jpg")
    Image.fromarray(_gradient(400, 300)[:, :, ::-1]).save(src / "b.jpg")
    out = tmp_path / "out"
    core = FocalPointAlignerCore({"input_folder": str(src), "output_folder": str(out),
                                  "target_width": 640, "target_height": 360})
    core.navigate_to(0)
    cs = place_preset_crop_scale("fit", 400, 300, 640, 360)
    core.set_focal_point(200, 150, crop_scale=cs, framing="place", place_x=0.5, place_y=0.5,
                         trim=[50, 0, 300, 300])
    core.navigate_to(1)
    core.set_focal_point(200, 150)
    core.save_focal_points()
    assert core.export_aligned(out) == 2
    assert (out / "0000.png").is_file() and (out / "0001.jpg").is_file()
    png = np.array(Image.open(out / "0000.png"))
    assert png.shape == (360, 640, 4)
    assert png[:, :, 3].min() == 0 and png[:, :, 3].max() == 255

    data = json.loads((src / "focal_points.json").read_text())
    assert data["a.jpg"]["framing"] == "place"
    assert data["a.jpg"]["trim"] == [50.0, 0.0, 300.0, 300.0]
    assert "framing" not in data["b.jpg"]

    again = FocalPointAlignerCore({"input_folder": str(src), "output_folder": str(out),
                                   "target_width": 640, "target_height": 360})
    snap = again.session_snapshot()["images"]
    assert snap[0]["framing"] == "place" and snap[0]["trim"] == [50.0, 0.0, 300.0, 300.0]
    assert snap[1]["framing"] == "fill"

    # Switching back to Fill replaces the PNG with a JPEG (no stale file).
    again.navigate_to(0)
    again.set_focal_point(200, 150, framing="fill")
    again.export_aligned(out)
    assert (out / "0000.jpg").is_file() and not (out / "0000.png").exists()


def test_default_framing_applies_to_untouched_items(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    Image.fromarray(_gradient()).save(src / "a.jpg")
    core = FocalPointAlignerCore({"input_folder": str(src), "target_width": 64, "target_height": 36})
    core.set_default_framing("place")
    assert core.framing_for(0)["framing"] == "place"
    again = FocalPointAlignerCore({"input_folder": str(src), "target_width": 64, "target_height": 36})
    assert again.default_framing == "place"


PARITY_CASES = [
    # focal, orig, target, crop_scale, place
    ((150, 120), (400, 300), (160, 90), 1.0, (0.5, 0.5)),
    ((10, 290), (400, 300), (1920, 1080), 3.5, (0.2, 0.9)),
    ((2000, 1000), (4000, 3000), (1080, 1350), 12.0, (0.5, 0.3)),
    ((60, 30), (120, 60), (640, 360), 0.25, (-0.2, 1.4)),
]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_js_port_matches_python():
    expected = []
    for (fx, fy), (ow, oh), (tw, th), cs, (px, py) in PARITY_CASES:
        expected.append({
            "rect": list(compute_place_rect(fx, fy, ow, oh, tw, th, cs, px, py)),
            "fit": place_preset_crop_scale("fit", ow, oh, tw, th),
            "fill": place_preset_crop_scale("fill", ow, oh, tw, th),
        })
    script = """
import * as c from %s;
const cases = %s;
const out = cases.map(([[fx, fy], [ow, oh], [tw, th], cs, [px, py]]) => {
  const r = c.computePlaceRect(fx, fy, ow, oh, tw, th, cs, px, py);
  return { rect: [r.x, r.y, r.w, r.h],
           fit: c.placePresetCropScale('fit', ow, oh, tw, th),
           fill: c.placePresetCropScale('fill', ow, oh, tw, th) };
});
console.log(JSON.stringify(out));
""" % (json.dumps((ROOT / "web" / "src" / "crop.js").as_uri()), json.dumps(PARITY_CASES))
    proc = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, check=True)
    got = json.loads(proc.stdout)
    for g, e in zip(got, expected):
        assert g["rect"] == pytest.approx(e["rect"], abs=1e-6)
        assert g["fit"] == pytest.approx(e["fit"], abs=1e-9)
        assert g["fill"] == pytest.approx(e["fill"], abs=1e-9)


def test_framing_endpoint_leaves_focal_alone(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    src = tmp_path / "src"
    src.mkdir()
    Image.fromarray(_gradient()).save(src / "a.jpg")
    client = TestClient(api_app.app)
    r = client.post("/session", json={"input_folder": str(src), "output_folder": str(tmp_path / "out"),
                                      "target_width": 64, "target_height": 36})
    assert r.status_code == 200, r.text
    r = client.post("/framing", json={"index": 0, "framing": "place", "trim": [10, 10, 100, 80]})
    img = r.json()["images"][0]
    assert img["framing"] == "place" and img["trim"] == [10.0, 10.0, 100.0, 80.0]
    assert img["focal"] is None and not img["completed"]
    r = client.post("/framing", json={"index": 0, "clear_trim": True})
    assert r.json()["images"][0]["trim"] is None
    r = client.post("/session/defaults", json={"default_framing": "place"})
    assert r.json()["default_framing"] == "place"
    saved = json.loads((src / "focal_points.json").read_text())
    assert saved["a.jpg"]["framing"] == "place" and "focal_x" not in saved["a.jpg"]
    assert saved["_meta"]["default_framing"] == "place"
