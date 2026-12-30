"""The file contracts the Aligner writes and reads (td-interop/contracts/CONTRACTS.md): focal_points.json (fpa.focal),
fpa_export.json (fpa.export) and the montage.json tags (montage.sidecar) it writes are checked with the shared
contract_check.py, and the Aligner reads every shared sample (DepthSeg's focal_points.json and sidecars, the
results manifest) and keeps the other tools' keys.

From td-interop/contracts/tool_tests/aligner (td-interop 1435d41). The contracts are found in $INTEROP_CONTRACTS,
tests/contracts/ (a copy of td-interop/contracts: contract_check.py, schemas/, samples/; re-copy when they change),
or td-interop/contracts on this machine. CONTRACTS.md mismatches 4 (versions) and 12 (one-text tags) are fixed in
0.6.4, so their xfail marks are gone.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
from pathlib import Path

import cv2
import numpy as np
import pytest

import provenance
import tags as montage_tags
from aligner_core import FocalPointAlignerCore
from data_files import data_file_filter

ROOT = Path(__file__).resolve().parent.parent


def _contracts_dir():
    for c in (os.environ.get("INTEROP_CONTRACTS"), ROOT / "tests" / "contracts",
              Path.home() / "Dev" / "td-interop" / "contracts", Path(r"C:\Dev\td-interop\contracts")):
        if c and (Path(c) / "contract_check.py").is_file():
            return Path(c)
    return None


CDIR = _contracts_dir()
if CDIR is None:
    pytest.skip("td-interop/contracts not found (set INTEROP_CONTRACTS)", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("contract_check", CDIR / "contract_check.py")
CC = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(CC)
OTHER_TOP = ("arrangements", "arrangement_reversed", "arrangement_methods", "arrangement_modified", "original_names",
             "preview_state", "duplicates")


def sample(cid, name) -> Path:
    """``name`` may hold a * : td-interop's own copy names some samples after other media."""
    folder = Path(CC.SAMPLES) / cid
    return next(iter(sorted(folder.glob(name)))) if "*" in name else folder / name


def load(p):
    return CC.load_sample(str(p))


def _entries(data: dict) -> dict:
    return {k: v for k, v in data.items() if not k.startswith("_") and isinstance(v, dict) and k not in OTHER_TOP}


def _media(path: Path, entry: dict | None = None):
    """A stand-in for a media file: the size (and frames) its entry says, small."""
    entry = entry or {}
    w, h = int(entry.get("original_width") or 64), int(entry.get("original_height") or 48)
    if path.suffix.lower() in (".mp4", ".mov"):
        n = int(entry.get("frame_count") or 12)
        wr = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), float(entry.get("fps") or 30.0), (64, 36))
        for _ in range(n):
            wr.write(np.zeros((36, 64, 3), np.uint8))
        wr.release()
    else:
        cv2.imwrite(str(path), np.zeros((h, w, 3), np.uint8))


def _folder_for(tmp_path: Path, focal_sample: str) -> Path:
    d = tmp_path / "media"
    d.mkdir()
    data = load(sample("fpa.focal", focal_sample))
    for name, e in _entries(data).items():
        _media(d / name, e)
    shutil.copy(sample("fpa.focal", focal_sample), d / "focal_points.json")
    return d


def _core(folder: Path, tmp_path: Path) -> FocalPointAlignerCore:
    return FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 1920, "target_height": 1080})


def _saved(folder: Path) -> dict:
    return json.loads((folder / "focal_points.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- what the Aligner writes

def test_focal_points_export_and_tags_are_valid(tmp_path):
    d = tmp_path / "picks"
    d.mkdir()
    _media(d / "a.jpg", {"original_width": 1920, "original_height": 1080})
    _media(d / "b.jpg", {"original_width": 1080, "original_height": 1350})
    _media(d / "walk.mp4", {"frame_count": 30})
    core = _core(d, tmp_path)
    names = [f.name for f in core.image_files]
    core.navigate_to(names.index("a.jpg"))
    core.set_focal_point(1210.5, 488.0, crop_scale=1.25)
    core.set_hold(names.index("a.jpg"), 48)
    core.navigate_to(names.index("b.jpg"))
    core.set_focal_point(540, 600)
    core.set_framing(names.index("b.jpg"), framing="place", place_x=0.25, place_y=0.5)
    v = names.index("walk.mp4")
    core.navigate_to(v)
    core.set_video_range(v, in_frame=2, out_frame=27, work_frame=12)
    core.set_focal_point(40, 20, keyframe_frame=2)
    core.save_focal_points()
    assert CC.validate("fpa.focal", _saved(d), strict=True) == []
    out = tmp_path / "picks_aligned"
    out.mkdir()
    core.write_export_record(out, "landscape", {i: "%04d%s" % (i, ".mp4" if core.is_video(i) else ".jpg")
                                                for i in range(len(core.image_files))})
    assert CC.validate("fpa.export", str(out / "fpa_export.json"), strict=True) == []
    montage_tags.edit_tags(d, ["a.jpg", "walk.mp4"], add=["garden walk", "dawn"])
    assert CC.validate("montage.sidecar", str(d / "montage.json"), strict=True) == []


def test_saving_over_depthseg_keeps_its_keys(tmp_path):
    d = _folder_for(tmp_path, "depthseg.focal_points.json")
    before = load(sample("fpa.focal", "depthseg.focal_points.json"))
    core = _core(d, tmp_path)
    core.navigate_to([f.name for f in core.image_files].index("video.mp4"))
    core.set_focal_point(930.0, 470.0, keyframe_frame=150)
    core.save_focal_points()
    after = _saved(d)
    assert CC.validate("fpa.focal", after, strict=True) == []
    assert after["_depthseg_focus"] == before["_depthseg_focus"]
    assert after["depth.mp4"]["keyframes"] == before["depth.mp4"]["keyframes"]


def test_tags_keep_depthseg_keys(tmp_path):
    shutil.copy(sample("montage.sidecar", "depthseg_package.montage.json"), tmp_path / "montage.json")
    before = load(sample("montage.sidecar", "depthseg_package.montage.json"))
    montage_tags.edit_tags(tmp_path, ["video.mp4"], add=["night"])
    after = montage_tags.read_sidecar(tmp_path)
    assert CC.validate("montage.sidecar", after, strict=True) == []
    for k in ("_depthseg", "_written_by", "skip", "tags", "written_by", "written_at"):
        assert after[k] == before[k], k
    assert after["assets"]["depth.mp4"] == before["assets"]["depth.mp4"]


def test_does_not_write_over_an_unknown_major_version(tmp_path):
    d = _folder_for(tmp_path, "aligner.focal_points.json")
    data = _saved(d)
    data["_meta"]["version"] = "3.0"
    (d / "focal_points.json").write_text(json.dumps(data))
    core = _core(d, tmp_path)
    core.navigate_to(0)
    core.set_focal_point(10, 10)
    core.save_focal_points()
    assert _saved(d)["_meta"]["version"] == "3.0"


def test_tags_do_not_write_over_an_unknown_sidecar_version(tmp_path):
    data = load(sample("montage.sidecar", "aligner.montage.json"))
    data["_meta"]["version"] = 1
    (tmp_path / "montage.json").write_text(json.dumps(data))
    try:
        montage_tags.edit_tags(tmp_path, ["garden_dawn.jpg"], add=["new"])
    except montage_tags.SidecarError:
        pass
    assert json.loads((tmp_path / "montage.json").read_text()) == data


# ---------------------------------------------------------------- what the Aligner reads

@pytest.mark.parametrize("name", [p.name for p in sorted(Path(CC.SAMPLES, "fpa.focal").glob("*.json"))])
def test_core_reads_every_focal_sample(tmp_path, name):
    data = load(sample("fpa.focal", name))
    d = _folder_for(tmp_path, name)
    core = _core(d, tmp_path)
    discarded = set(data.get("discarded") or [])
    assert len(core.completed) == sum(1 for n, e in _entries(data).items() if "focal_x" in e and n not in discarded)
    core.save_focal_points()                    # a save keeps every other tool's key
    after = _saved(d)
    assert CC.validate("fpa.focal", after, strict=True) == []
    for k in [k for k in data if k.startswith("_") and k != "_meta"]:
        assert after[k] == data[k], k


@pytest.mark.parametrize("name", [p.name for p in sorted(Path(CC.SAMPLES, "montage.sidecar").glob("*.json"))])
def test_reads_every_sidecar(tmp_path, name):
    shutil.copy(sample("montage.sidecar", name), tmp_path / "montage.json")
    assert montage_tags.read_sidecar(tmp_path) == load(sample("montage.sidecar", name))


def test_leaves_depthseg_data_files_out(tmp_path):
    td = tmp_path / "touchdesigner"
    td.mkdir()
    shutil.copy(sample("depthseg.manifest", "video_*.depthseg_manifest.json"), tmp_path / "depthseg_manifest.json")
    is_data = data_file_filter(td)
    assert is_data("distance.mp4") and not is_data("video.mp4") and not is_data("depth.mp4")
    masks = tmp_path / "photos_set" / "touchdesigner" / "masks"
    masks.mkdir(parents=True)
    shutil.copy(sample("depthseg.manifest", "photo_set_*.depthseg_manifest.json"),
                tmp_path / "photos_set" / "depthseg_manifest.json")
    assert not data_file_filter(masks)("mask_000001.png")          # a matte is media to the Aligner


def test_export_paths_resolve(tmp_path):
    rec = load(sample("fpa.export", "aligner.fpa_export.json"))
    assert str(provenance.resolve_stored(rec, "focal_points", tmp_path)).endswith("focal_points.json")
    assert str(provenance.resolve_stored(rec["files"][0], "source_path", tmp_path)).endswith("_dawn.jpg")
