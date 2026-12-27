"""Montage tags in montage.json: format, preservation, atomic writes, refusals, key moves."""

from __future__ import annotations

import json
import os
from collections import Counter
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import api.app as api_app
import tags as montage_tags
from aligner_core import FocalPointAlignerCore
from batch import fix_media_extensions


def _sidecar(folder: Path) -> dict:
    return json.loads((folder / "montage.json").read_text(encoding="utf-8"))


def _write_sidecar(folder: Path, data) -> None:
    (folder / "montage.json").write_text(json.dumps(data), encoding="utf-8")


def _imgs(folder: Path, n=3) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        img = np.zeros((120, 160, 3), dtype=np.uint8)
        img[:] = (i * 30, 60, 90)
        cv2.imwrite(str(folder / f"im{i:02d}.jpg"), img)
    return folder


# ---------------------------------------------------------------- format


def test_new_sidecar_format(tmp_path):
    out = montage_tags.edit_tags(tmp_path, ["a.jpg", "b.jpg"], add=["Night", "  Neon Sign ", "night"])
    assert out == {"a.jpg": ["neon_sign", "night"], "b.jpg": ["neon_sign", "night"]}
    data = _sidecar(tmp_path)
    assert {k: data["_meta"][k] for k in ("format", "version")} == {"format": "montage.sidecar", "version": 0}
    assert data["_meta"]["written_by"].startswith("Focal Point Aligner ") and data["_meta"]["written_at"]
    assert data["assets"]["a.jpg"] == {"tags": ["neon_sign", "night"]}
    # library.write_json_atomic(..., sort_keys=True): indent 1, sorted keys
    text = (tmp_path / "montage.json").read_text(encoding="utf-8")
    assert text == json.dumps(data, indent=1, sort_keys=True)


def test_comma_separated_and_bad_tags(tmp_path):
    out = montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["red, blue;green"])
    assert out["a.jpg"] == ["blue", "green", "red"]
    with pytest.raises(ValueError):
        montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["a|b"])
    with pytest.raises(ValueError):
        montage_tags.edit_tags(tmp_path, ["../x.jpg"], add=["ok"])
    assert _sidecar(tmp_path)["assets"]["a.jpg"]["tags"] == ["blue", "green", "red"]


def test_preserves_other_keys_and_drops_empty_entries(tmp_path):
    _write_sidecar(tmp_path, {
        "_meta": {"format": "montage.sidecar", "version": 0},
        "tags": ["folder_tag"],
        "custom_top": {"keep": 1},
        "assets": {
            "a.jpg": {"tags": ["old"], "sound": "own", "relations": [{"to": "b.jpg"}],
                      "thread": "t1", "note": "n", "resolve": {"keywords": ["old"]}},
            "b.jpg": {"tags": ["gone"]},
            "c.jpg": {"note": "untouched"},
        },
    })
    montage_tags.edit_tags(tmp_path, ["a.jpg", "b.jpg"], add=["new"], remove=["old", "gone"])
    montage_tags.edit_tags(tmp_path, ["b.jpg"], remove=["new"])
    data = _sidecar(tmp_path)
    assert data["custom_top"] == {"keep": 1}
    assert data["tags"] == ["folder_tag"]
    a = data["assets"]["a.jpg"]
    assert a["tags"] == ["new"]
    assert a["sound"] == "own" and a["thread"] == "t1" and a["note"] == "n"
    assert a["relations"] == [{"to": "b.jpg"}] and a["resolve"] == {"keywords": ["old"]}
    assert "b.jpg" not in data["assets"]          # nothing left in it
    assert data["assets"]["c.jpg"] == {"note": "untouched"}
    # a remove that empties tags but leaves other keys keeps the entry without 'tags'
    montage_tags.edit_tags(tmp_path, ["a.jpg"], remove=["new"])
    assert "tags" not in _sidecar(tmp_path)["assets"]["a.jpg"]


def test_no_write_when_nothing_changes(tmp_path):
    _write_sidecar(tmp_path, {"assets": {"a.jpg": {"tags": ["x"]}}})
    before = (tmp_path / "montage.json").read_text()
    out = montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["X"], remove=["absent"])
    assert out == {"a.jpg": ["x"]}
    assert (tmp_path / "montage.json").read_text() == before   # untouched (no _meta added)


def test_atomic_write_leaves_no_temp_and_keeps_old_file_on_failure(tmp_path, monkeypatch):
    montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["one"])
    assert [p.name for p in tmp_path.iterdir()] == ["montage.json"]
    before = (tmp_path / "montage.json").read_text()

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(montage_tags.os, "replace", boom)
    with pytest.raises(OSError):
        montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["two"])
    assert (tmp_path / "montage.json").read_text() == before
    assert [p.name for p in tmp_path.iterdir()] == ["montage.json"]


# ---------------------------------------------------------------- refusals


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '{"assets": []}', '{"tags": 5}'])
def test_refuses_unreadable_sidecar(tmp_path, content):
    (tmp_path / "montage.json").write_text(content, encoding="utf-8")
    with pytest.raises(montage_tags.SidecarError):
        montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["x"])
    assert (tmp_path / "montage.json").read_text(encoding="utf-8") == content
    info = montage_tags.folder_tags(tmp_path, ["a.jpg"])
    assert info["available"] is False and info["error"]
    assert info["files"] == {"a.jpg": []}


@pytest.mark.parametrize("flag", [("st_flags", montage_tags.SF_DATALESS),  # macOS
                                  ("st_file_attributes", 0x500000)])       # Windows: recall on access + unpinned
def test_refuses_online_only_without_reading(tmp_path, monkeypatch, flag):
    _write_sidecar(tmp_path, {"assets": {"a.jpg": {"tags": ["x"]}}})
    real_stat = os.stat

    class FakeStat:
        def __init__(self, st):
            self._st = st
            setattr(self, flag[0], flag[1])

        def __getattr__(self, name):
            return getattr(self._st, name)

    def fake_stat(path, *a, **kw):
        st = real_stat(path, *a, **kw)
        return FakeStat(st) if str(path).endswith("montage.json") else st

    def no_open(*a, **kw):
        raise AssertionError("online-only sidecar must not be opened")

    monkeypatch.setattr(montage_tags.os, "stat", fake_stat)
    monkeypatch.setattr("builtins.open", no_open)
    with pytest.raises(montage_tags.SidecarError, match="online-only"):
        montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["y"])
    assert montage_tags.folder_tags(tmp_path, ["a.jpg"])["available"] is False
    with pytest.raises(montage_tags.SidecarError):
        montage_tags.rename_keys(tmp_path, {"a.jpg": "b.jpg"})


# ---------------------------------------------------------------- key moves


def test_rename_and_copy_keys(tmp_path):
    _write_sidecar(tmp_path, {"assets": {
        "a.png": {"tags": ["x"], "note": "n", "resolve": {"keywords": ["x"]}, "resolve_sent": ["x"]},
        "b.jpg": {"tags": ["stale"]},
        "c.webp": {"tags": ["y"]},
    }})
    assert montage_tags.rename_keys(tmp_path, {"a.png": "a.jpg", "c.webp": "b.jpg", "zz": "q"})
    assets = _sidecar(tmp_path)["assets"]
    assert "a.png" not in assets and assets["a.jpg"]["note"] == "n"
    assert assets["a.jpg"]["resolve"] == {"keywords": ["x"]}       # rename keeps sync state
    assert assets["b.jpg"]["tags"] == ["stale", "y"]                # merged into an existing entry
    assert montage_tags.copy_key(tmp_path, "a.jpg", "a__dup.jpg")
    dup = _sidecar(tmp_path)["assets"]["a__dup.jpg"]
    assert dup == {"tags": ["x"], "note": "n"}                      # no Resolve sync state
    assert not montage_tags.copy_key(tmp_path, "nope.jpg", "nope__dup.jpg")


def test_fix_extensions_moves_sidecar_entry(tmp_path):
    buf = BytesIO()
    Image.new("RGB", (20, 10), (200, 0, 0)).save(buf, format="JPEG")
    (tmp_path / "pic.webp").write_bytes(buf.getvalue())
    _write_sidecar(tmp_path, {"assets": {"pic.webp": {"tags": ["red"]}}})
    report = fix_media_extensions(tmp_path)
    assert report["renamed"][0]["to"] == "pic.jpg"
    assert report["sidecar_updated"] is True
    assert _sidecar(tmp_path)["assets"] == {"pic.jpg": {"tags": ["red"]}}


def test_fix_extensions_refuses_with_unreadable_sidecar(tmp_path):
    buf = BytesIO()
    Image.new("RGB", (20, 10), (200, 0, 0)).save(buf, format="JPEG")
    (tmp_path / "pic.webp").write_bytes(buf.getvalue())
    (tmp_path / "montage.json").write_text("{broken", encoding="utf-8")
    report = fix_media_extensions(tmp_path)
    assert report["error"] and report["renamed"] == []
    assert (tmp_path / "pic.webp").exists()


def test_duplicate_copies_tags(tmp_path):
    src = _imgs(tmp_path / "in", n=2)
    _write_sidecar(src, {"assets": {"im00.jpg": {"tags": ["cat"], "resolve_stale": ["x"]}}})
    core = FocalPointAlignerCore({"input_folder": str(src), "output_folder": str(tmp_path / "out")})
    assert [p.name for p in core.image_files] == ["im00.jpg", "im01.jpg"]
    core.navigate_to(0)
    ok, err = core.duplicate_current()
    assert ok, err
    assets = _sidecar(src)["assets"]
    assert assets["im00__dup.jpg"] == {"tags": ["cat"]}
    assert assets["im00.jpg"]["resolve_stale"] == ["x"]


# ---------------------------------------------------------------- vocabulary


def test_library_vocabulary_and_overrides(tmp_path, monkeypatch):
    index = tmp_path / "index.json"
    index.write_text(json.dumps({"assets": [
        {"tags": ["cats", "kind:image", "offline", "Night"]},
        {"tags": ["cats", "discarded", "folder:x"]},
    ]}), encoding="utf-8")
    assert montage_tags.library_vocabulary(index) == Counter({"cats": 2, "night": 1})
    assert montage_tags.library_vocabulary(tmp_path / "missing.json") == Counter()
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    assert montage_tags.library_vocabulary(tmp_path / "bad.json") == Counter()

    monkeypatch.delenv(montage_tags.LIBRARY_INDEX_ENV, raising=False)
    monkeypatch.setenv("FPA_MONTAGE_ROOT", str(tmp_path / "no-montage"))
    import montage_home
    assert montage_tags.library_index_path({}) == montage_home.CACHE_INDEX
    assert montage_tags.library_index_path({"montage_index": str(index)}) == index
    assert montage_tags.library_index_path({"montage_index": ""}) is None
    monkeypatch.setenv(montage_tags.LIBRARY_INDEX_ENV, str(tmp_path / "env.json"))
    assert montage_tags.library_index_path({"montage_index": str(index)}) == tmp_path / "env.json"

    info = {"files": {"a.jpg": ["cats", "dogs"], "b.jpg": ["dogs"]}, "folder_tags": ["here"]}
    vocab = montage_tags.vocabulary(info, montage_tags.library_vocabulary(index))
    assert vocab == {"cats": 3, "dogs": 2, "here": 1, "night": 1}
    assert list(vocab) == ["cats", "dogs", "here", "night"]


# ---------------------------------------------------------------- API


@pytest.fixture
def client(tmp_path, monkeypatch):
    api_app._session = None
    api_app._batch = None
    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "config.json")
    index = tmp_path / "index.json"
    index.write_text(json.dumps({"assets": [{"tags": ["library_tag", "kind:image"]}]}), encoding="utf-8")
    monkeypatch.setenv(montage_tags.LIBRARY_INDEX_ENV, str(index))
    return TestClient(api_app.app)


def _open(client, tmp_path):
    src = _imgs(tmp_path / "in")
    r = client.post("/session", json={
        "input_folder": str(src), "output_folder": str(tmp_path / "out"),
        "target_width": 160, "target_height": 90,
    })
    assert r.status_code == 200, r.text
    return src


def test_api_tags_roundtrip(client, tmp_path):
    assert client.get("/tags").status_code == 409          # no session
    src = _open(client, tmp_path)
    r = client.get("/tags")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["available"] is True
    assert data["files"] == {"im00.jpg": [], "im01.jpg": [], "im02.jpg": []}
    assert data["vocabulary"] == {"library_tag": 1}

    r = client.post("/tags", json={"files": ["im00.jpg", "im01.jpg"], "add": ["Night, rain"]})
    assert r.status_code == 200, r.text
    assert r.json()["files"] == {"im00.jpg": ["night", "rain"], "im01.jpg": ["night", "rain"]}
    r = client.post("/tags", json={"files": ["im01.jpg"], "remove": ["rain"]})
    assert r.json()["files"] == {"im01.jpg": ["night"]}
    assert _sidecar(src)["assets"]["im01.jpg"] == {"tags": ["night"]}

    data = client.get("/tags").json()
    assert data["files"]["im00.jpg"] == ["night", "rain"]
    assert list(data["vocabulary"])[0] == "night"

    assert client.post("/tags", json={"files": ["other.jpg"], "add": ["x"]}).status_code == 400
    assert client.post("/tags", json={"files": [], "add": ["x"]}).status_code == 400
    assert client.post("/tags", json={"files": ["im00.jpg"], "add": ["a(b"]}).status_code == 400


def test_api_tags_refuses_unreadable(client, tmp_path):
    src = _open(client, tmp_path)
    (src / "montage.json").write_text("{oops", encoding="utf-8")
    data = client.get("/tags").json()
    assert data["available"] is False and "montage.json" in data["error"]
    r = client.post("/tags", json={"files": ["im00.jpg"], "add": ["x"]})
    assert r.status_code == 409
    assert "Tags not saved" in r.json()["detail"]
    assert (src / "montage.json").read_text(encoding="utf-8") == "{oops"


def test_rename_onto_each_others_names_keeps_tags_apart(tmp_path):
    """Work in place numbers a.jpg and a.png as 0000_a.jpg and 0001_a.jpg; exported again in the other
    order they swap names."""
    folder = tmp_path / "set"
    folder.mkdir()
    montage_tags.edit_tags(folder, ["0000_a.jpg"], add=["one"])
    montage_tags.edit_tags(folder, ["0001_a.jpg"], add=["two"])
    assert montage_tags.rename_keys(folder, {"0000_a.jpg": "0001_a.jpg", "0001_a.jpg": "0000_a.jpg"})
    assert montage_tags.folder_tags(folder, ["0000_a.jpg", "0001_a.jpg"])["files"] == {
        "0000_a.jpg": ["two"], "0001_a.jpg": ["one"]}


def test_a_file_another_program_is_reading_is_written_a_moment_later(tmp_path, monkeypatch):
    """Windows refuses to replace a file while Montage reads it: the tag was not saved, and an
    export was reported as failed after all its files had been written."""
    _imgs(tmp_path / "set", 1)
    core = FocalPointAlignerCore({"input_folder": str(tmp_path / "set"), "output_folder": str(tmp_path / "out"),
                                  "target_width": 8, "target_height": 8})
    core.focal_points[0] = (2, 2)
    real, refused = os.replace, set()

    def busy(src, dst):
        if Path(dst).name in ("montage.json", "fpa_export.json") and str(dst) not in refused:
            refused.add(str(dst))
            raise PermissionError(13, "Access is denied")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", busy)      # Path.replace uses it too
    montage_tags.write_sidecar(tmp_path / "set", {"assets": {"a.jpg": {"tags": ["x"]}}})
    assert core.export_aligned(core.output_folder) == 1
    assert len(refused) == 2 and (tmp_path / "out" / "fpa_export.json").is_file()
