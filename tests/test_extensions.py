"""Image extensions follow the contents, for new downloads and existing folders."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

import import_download
from aligner_core import FocalPointAlignerCore
from batch import fix_media_extensions, fix_media_extensions_tree
from import_download import image_extension_for, sniff_image_format


def _bytes(fmt: str, size=(40, 30), color=(200, 40, 40)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


@pytest.mark.parametrize("fmt,ext", [("JPEG", ".jpg"), ("PNG", ".png"), ("WEBP", ".webp"),
                                      ("GIF", ".gif"), ("BMP", ".bmp"), ("TIFF", ".tiff")])
def test_extension_from_contents(fmt, ext):
    data = _bytes(fmt)
    assert sniff_image_format(data[:16]) == fmt
    assert image_extension_for(data) == ext


def test_download_uses_contents_not_url(tmp_path, monkeypatch):
    payloads = {
        "https://cdn.test/a/photo.webp": _bytes("JPEG"),     # JPEG served for .webp
        "https://cdn.test/b/poster.png": _bytes("WEBP"),     # WebP served for .png
        "https://cdn.test/c/plain.jpeg": _bytes("JPEG"),     # .jpeg is a valid JPEG spelling
        "https://cdn.test/d/noext": _bytes("PNG"),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=payloads[str(request.url)],
                              headers={"Content-Type": "image/webp"})

    real_client = httpx.Client

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(import_download.httpx, "Client", fake_client)
    out = tmp_path / "dl"
    report = import_download.download_images(list(payloads), out)
    assert report["downloaded"] == 4
    names = sorted(p.name for p in out.iterdir())
    assert names == sorted([
        "photo_40x30_0.jpg",
        "poster_40x30_1.webp",
        "plain_40x30_2.jpeg",
        "noext_40x30_3.png",
    ])


def test_fix_folder_keeps_focal_points(tmp_path):
    folder = tmp_path / "set"
    folder.mkdir()
    (folder / "a-0.webp").write_bytes(_bytes("JPEG", size=(80, 60)))   # wrong
    (folder / "b-1.png").write_bytes(_bytes("WEBP", size=(80, 60)))    # wrong
    (folder / "c-2.jpg").write_bytes(_bytes("JPEG", size=(80, 60)))    # right
    (folder / "taken.png").write_bytes(_bytes("PNG", size=(80, 60)))
    (folder / "taken.webp").write_bytes(_bytes("PNG", size=(80, 60)))  # wrong, target exists

    core = FocalPointAlignerCore({"input_folder": str(folder), "target_width": 40, "target_height": 30})
    idx = [f.name for f in core.image_files].index("a-0.webp")
    core.navigate_to(idx)
    core.set_focal_point(10, 20)
    core.confirm_and_save()

    dry = fix_media_extensions(folder, dry_run=True)
    assert {r["from"] for r in dry["renamed"]} == {"a-0.webp", "b-1.png", "taken.webp"}
    assert (folder / "a-0.webp").exists()

    report = fix_media_extensions(folder)
    moves = {r["from"]: r["to"] for r in report["renamed"]}
    assert moves == {"a-0.webp": "a-0.jpg", "b-1.png": "b-1.webp", "taken.webp": "taken_2.png"}
    assert report["json_updated"]

    data = json.loads((folder / "focal_points.json").read_text())
    assert "a-0.webp" not in data and "a-0.jpg" in data
    assert "a-0.jpg" in data["order"] and "a-0.webp" not in data["order"]

    reopened = FocalPointAlignerCore({"input_folder": str(folder), "target_width": 40, "target_height": 30})
    i = [f.name for f in reopened.image_files].index("a-0.jpg")
    fx, fy = reopened.focal_points[i]
    assert (round(fx), round(fy)) == (10, 20)

    assert fix_media_extensions(folder)["renamed"] == []


def test_fix_tree_skips_aligned(tmp_path):
    root = tmp_path / "root"
    (root / "one").mkdir(parents=True)
    (root / "one_aligned").mkdir()
    (root / "one" / "x.png").write_bytes(_bytes("JPEG"))
    (root / "one_aligned" / "0000.png").write_bytes(_bytes("JPEG"))
    report = fix_media_extensions_tree(root)
    assert report["renamed"] == 1
    assert (root / "one" / "x.jpg").exists()
    assert (root / "one_aligned" / "0000.png").exists()


def test_api_fix_extensions(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "config.json")
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "y.webp").write_bytes(_bytes("JPEG"))
    client = TestClient(api_app.app)
    r = client.post("/media/fix-extensions", json={"folder": str(folder)})
    assert r.status_code == 200
    assert r.json()["renamed"][0]["to"] == "y.jpg"


def test_a_file_that_cannot_be_renamed_does_not_part_the_others_from_their_focal_points(tmp_path, monkeypatch):
    """One picture is open in another program (Windows): the ones renamed before it lost their focal points."""
    for name in ("a.png", "b.png", "c.png"):
        (tmp_path / name).write_bytes(_bytes("JPEG"))
    path = tmp_path / "focal_points.json"
    path.write_text(json.dumps({"_meta": {"version": "2.0"}, "order": ["c.png", "b.png", "a.png"],
                                **{f"{n}.png": {"focal_x": i, "focal_y": i} for i, n in enumerate("abc")}}))
    real = Path.rename

    def rename(self, target):
        if self.name == "b.png":
            raise PermissionError(13, "in use")
        return real(self, target)

    with monkeypatch.context() as m:
        m.setattr(Path, "rename", rename)
        report = fix_media_extensions(tmp_path)
    assert "b.png" in report["error"] and [r["from"] for r in report["renamed"]] == ["a.png", "c.png"]
    data = json.loads(path.read_text())
    assert data["order"] == ["c.jpg", "b.png", "a.jpg"]
    assert [data[k]["focal_x"] for k in ("a.jpg", "b.png", "c.jpg")] == [0, 1, 2]
    # A focal_points.json that cannot be read: nothing is renamed, they could not follow.
    path.write_text("{half synced")
    report = fix_media_extensions(tmp_path)
    assert "cannot be read" in report["error"] and report["renamed"] == [] and (tmp_path / "b.png").is_file()


def test_a_renamed_file_keeps_its_focal_point_when_a_deleted_one_had_that_name(tmp_path):
    """focal_points.json keeps the entries of files that are gone: a.png, really a JPEG, becomes a.jpg."""
    (tmp_path / "a.png").write_bytes(_bytes("JPEG"))
    path = tmp_path / "focal_points.json"
    path.write_text(json.dumps({"_meta": {"version": "2.0"}, "order": ["a.png"],
                                "a.png": {"focal_x": 1, "focal_y": 1}, "a.jpg": {"focal_x": 2, "focal_y": 2}}))
    assert fix_media_extensions(tmp_path)["renamed"][0]["to"] == "a.jpg"
    assert json.loads(path.read_text())["a.jpg"]["focal_x"] == 1
