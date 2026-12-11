"""JSON files are UTF-8 on every machine (Windows reads text in its ANSI code page by default).

The phone app, Montage and other tools write non-ASCII file names as raw UTF-8, so every reader and
writer passes ``encoding="utf-8"``; a Windows PC must see the same names as the Mac.
"""

import json
import shutil

import cv2
import numpy as np

import project as project_mod
from aligner_core import FocalPointAlignerCore, EXPORT_RECORD

NAMES = ["café.jpg", "Łódź 1.jpg"]   # "Ł" is 0xC5 0x81 in UTF-8; 0x81 is undefined in cp1252


def _folder(tmp_path):
    folder = tmp_path / "Ürlaub"
    folder.mkdir()
    for i, name in enumerate(NAMES):
        img = np.full((90, 160, 3), 40 + 60 * i, np.uint8)
        ok, buf = cv2.imencode(".jpg", img)
        (folder / name).write_bytes(buf.tobytes())
    return folder


def _raw_utf8(path, data):
    path.write_bytes(json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


def test_core_reads_utf8_focal_points_from_other_tools(tmp_path):
    folder = _folder(tmp_path)
    _raw_utf8(folder / "focal_points.json", {
        "_meta": {"version": "2.0", "made_on": "phone", "note": "Été"},
        "order": NAMES[::-1],
        NAMES[0]: {"focal_x": 10, "focal_y": 20, "crop_scale": 1.0},
        NAMES[1]: {"focal_x": 30, "focal_y": 40, "crop_scale": 1.0},
    })
    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 160, "target_height": 90})
    assert [p.name for p in core.image_files] == NAMES[::-1]
    assert core.focal_points[0] == (30, 40)
    assert core.focal_points[1] == (10, 20)
    core.save_focal_points()
    data = json.loads((folder / "focal_points.json").read_bytes().decode("utf-8"))
    assert data["_meta"]["note"] == "Été"
    assert data[NAMES[1]]["focal_x"] == 30

    core.export_aligned(str(tmp_path / "out"))
    rec = json.loads((tmp_path / "out" / EXPORT_RECORD).read_bytes().decode("utf-8"))
    assert rec["order"] == NAMES[::-1]
    assert core.export_status()["current"] is True


def test_external_change_with_utf8_is_merged_not_set_aside(tmp_path):
    folder = _folder(tmp_path)
    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 160, "target_height": 90})
    core.focal_points[0] = (5, 6)
    core.save_focal_points()
    theirs = json.loads((folder / "focal_points.json").read_bytes().decode("utf-8"))
    theirs[NAMES[1]] = {"focal_x": 70, "focal_y": 80, "crop_scale": 1.0, "other_tool": "Ünï"}
    _raw_utf8(folder / "focal_points.json", theirs)
    core.focal_points[0] = (7, 8)
    core.save_focal_points()
    assert not list(folder.glob("focal_points.json.external-*"))
    data = json.loads((folder / "focal_points.json").read_bytes().decode("utf-8"))
    assert data[NAMES[1]]["other_tool"] == "Ünï"


def test_project_reads_utf8_project_file(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    src = _folder(tmp_path)
    _raw_utf8(work / project_mod.PROJECT_FILE, {"version": 1, "mode": "copy",
                                                "sources": [{"name": "Ürlaub", "path": str(src), "added": "x"}]})
    proj = project_mod.Project(work)
    assert [s["name"] for s in proj.sources] == ["Ürlaub"]
