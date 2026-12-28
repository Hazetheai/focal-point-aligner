"""One Dropbox folder on a Mac and a Windows PC: Dropbox spells "ü" as u + dots on the Mac and as one character
on Windows, so what one computer wrote names the same file differently on the other. ``exact_names`` stands for
the Windows disk, where the other spelling is not found and two files may differ in nothing else."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import aligner_core
import api.app as api_app
import batch
import in_place
import phone_import
import provenance
import tags as montage_tags
from aligner_core import FocalPointAlignerCore
from project import Project
from tests.exact_names import NFC, NFD, exact_names

K = [f"Küche {i}.jpg" for i in range(4)]
MAC, PC = [NFD(n) for n in K], [NFC(n) for n in K]
SET = "Küche"


def _img(path: Path, color=(200, 40, 40), size=(80, 60)) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG")
    return path.read_bytes()


def _folder(folder: Path, names) -> Path:
    for i, name in enumerate(names):
        _img(folder / name, (40 * i, 80, 120))
    return folder


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _sidecar(folder: Path, assets: dict) -> None:
    _write(folder / "montage.json", {"_meta": {"format": "montage.sidecar", "version": 0}, "assets": assets})


def _assets(folder: Path) -> dict:
    return _json(folder / "montage.json")["assets"]


def _core(folder: Path, out: Path, **more) -> FocalPointAlignerCore:
    return FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(out),
                                  "target_width": 40, "target_height": 30, **more})


def _focal(x, when="2026-12-01T10:00:00", **more) -> dict:
    return {"focal_x": x, "focal_y": 5, "timestamp": when, **more}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    monkeypatch.setenv("FPA_MONTAGE_INDEX", "")
    monkeypatch.setattr(api_app, "_project", None)
    monkeypatch.setattr(api_app, "_session", None)
    return TestClient(api_app.app)


@pytest.fixture
def pc_disk(tmp_path, monkeypatch):
    exact_names(monkeypatch, tmp_path)


# ---------------------------------------------------------------- focal_points.json


def test_two_entries_for_one_picture_are_joined(tmp_path):
    """Up to 0.8.1 the Mac wrote its own entry beside the PC's: the later focal point counts, and what other
    tools wrote stays, whichever entry has it."""
    folder = _folder(tmp_path / "set", MAC[1:4])
    late = "2026-12-20T10:00:00"
    _write(folder / "focal_points.json", {
        "_meta": {"version": "2.0"},
        "order": [PC[2], MAC[1], PC[1], MAC[2], MAC[3]],
        "arrangements": {"original": [MAC[1], MAC[2], MAC[3], PC[1]], "1": [PC[3], PC[1], MAC[1], PC[2]]},
        PC[1]: _focal(11, late), MAC[1]: _focal(1, depthseg_track="a"),
        PC[2]: _focal(12, depthseg_track="b"), MAC[2]: _focal(2, late),
        PC[3]: _focal(13), MAC[3]: {"crop_scale": 1.0},
    })
    core = _core(folder, tmp_path / "out")
    assert [f.name for f in core.image_files] == [MAC[1], MAC[2], MAC[3]]
    assert [core.focal_points[i][0] for i in range(3)] == [11, 2, 13]
    assert core.arrangements == {"original": [MAC[1], MAC[2], MAC[3]], "1": [MAC[3], MAC[1], MAC[2]]}
    assert core.recall_arrangement("1") and [f.name for f in core.image_files] == [MAC[3], MAC[1], MAC[2]]
    data = _json(core.json_path)
    assert not set(PC) & set(data)
    assert data[MAC[1]]["depthseg_track"] == "a" and data[MAC[2]]["depthseg_track"] == "b"


def test_a_discarded_picture_does_not_hide_the_one_spelled_differently(tmp_path, pc_disk):
    folder = _folder(tmp_path / "set", [MAC[1], PC[1], MAC[2]])
    _write(tmp_path / "state" / "focal_points.json",
           {"_meta": {"version": "2.0"}, "discarded": [PC[1], PC[2]], MAC[1]: _focal(1), PC[1]: _focal(2)})
    core = _core(folder, tmp_path / "out", state_folder=str(tmp_path / "state"))
    assert [f.name for f in core.image_files] == [MAC[1]] and core.focal_points[0][0] == 1
    assert core.restore_discarded(PC[1]) == (True, None)
    assert [f.name for f in core.image_files] == [MAC[1], PC[1]] and core.focal_points[1][0] == 2


def test_a_discarded_picture_comes_back_on_the_other_computer(tmp_path, pc_disk):
    folder = _folder(tmp_path / "set", ["a.jpg"])
    _img(folder / "discarded" / "invalid" / PC[1])
    _write(folder / "focal_points.json", {"_meta": {"version": "2.0"}, "discarded": [MAC[1]], MAC[1]: _focal(3)})
    core = _core(folder, tmp_path / "out")
    assert core.discarded_names() == [PC[1]]
    assert core.restore_discarded(MAC[1]) == (True, None)
    assert core.focal_points == {1: (3, 5)}


def test_an_order_from_outside_the_page_is_found(tmp_path):
    core = _core(_folder(tmp_path / "set", MAC[1:3]), tmp_path / "out")
    assert core.save_arrangement_slot("1", [PC[2], PC[1]])
    assert core.arrangements["1"] == [MAC[2], MAC[1]]


# ---------------------------------------------------------------- exports


def test_an_export_from_the_pc_is_still_current(tmp_path):
    pc = _folder(tmp_path / "pc", PC[1:3])
    core = _core(pc, tmp_path / "out")
    core.focal_points = {0: (20, 20), 1: (30, 30)}
    core.save_focal_points()
    core.export_aligned(str(tmp_path / "out"))
    mac = _folder(tmp_path / "mac", MAC[1:3])
    shutil.copy2(pc / "focal_points.json", mac)
    core = _core(mac, tmp_path / "out")
    assert core.export_status() == {"current": True, "reason": None}
    core.focal_points[0] = (21, 20)
    assert core.export_status()["reason"] == "content"
    core.focal_points[0] = (20, 20)
    core.apply_arrange_order([1, 0])
    assert core.export_status()["reason"] == "order"


def test_originals_are_not_exported_over_when_their_folder_is_spelled_differently(tmp_path):
    folder = _folder(tmp_path / NFD(SET), ["0000.jpg", "0001.jpg"])
    before = (folder / "0000.jpg").read_bytes()
    core = _core(folder, tmp_path / "out")
    core.focal_points = {0: (20, 20)}
    if not (tmp_path / NFC(SET)).exists():
        pytest.skip("this disk tells the two folders apart")
    with pytest.raises(ValueError, match="folder of the originals"):
        core.export_aligned(str(tmp_path / NFC(SET)))
    assert (folder / "0000.jpg").read_bytes() == before


def test_a_data_movie_named_by_the_pc_is_left_out(tmp_path):
    folder = tmp_path / "work" / NFD(SET)
    _folder(folder, [NFD("Größe.jpg"), NFD("Tiefe ä.jpg"), "a.jpg"])
    _write(folder / "montage.json", {"skip": [NFC("Größe*")]})
    _write(folder.parent / "depthseg_manifest.json", {"format": "depthseg.manifest", "assets": [
        {"role": "depth", "path": NFC(f"{SET}/Tiefe ä.jpg")}, {"role": "picture", "path": f"{SET}/a.jpg"}]})
    assert [f.name for f in _core(folder, tmp_path / "out").image_files] == ["a.jpg"]


def test_a_skipped_file_does_not_take_the_other_spelling_along(tmp_path, pc_disk):
    folder = _folder(tmp_path / "set", [MAC[1], PC[1]])
    _write(folder / "montage.json", {"skip": [PC[1]]})
    assert [f.name for f in _core(folder, tmp_path / "out").image_files] == [MAC[1]]


# ---------------------------------------------------------------- Work in place, stopped on the other computer


def _spell(value, form):
    if isinstance(value, str):
        return form(value)
    if isinstance(value, dict):
        return {form(k): _spell(v, form) for k, v in value.items()}
    return [_spell(v, form) for v in value] if isinstance(value, list) else value


def _to_the_other_computer(folder: Path, form) -> None:
    """Dropbox spells every file name as the other computer does; what is written in the files stays."""
    for path in sorted(folder.rglob("*"), key=lambda p: -len(p.parts)):
        if form(path.name) != path.name:
            aside = path.with_name("on its way")
            path.rename(aside)
            aside.rename(path.with_name(form(path.name)))