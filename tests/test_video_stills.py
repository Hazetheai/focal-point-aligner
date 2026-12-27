"""Stills from a clip (TI-34): frames of a clip's trim become pictures in the set.

Built on a variable-frame-rate clip whose frames carry their index as grey levels, so a still
can be matched to the decoded frame it came from (frame n = the n-th decoded frame)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

import aligner_core
import montage_home
import tags as montage_tags
from aligner_core import (
    HOLD_FPS,
    STILLS_MAX,
    FocalPointAlignerCore,
    StillsError,
    ffmpeg_available,
    place_stills,
    section_frames,
    still_holds,
)
from project import Project
from tests.test_vfr_frames import _pattern, _sig

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "contracts"))
import contract_check as CC  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not (ffmpeg_available() and shutil.which("ffprobe")),
                                  reason="ffmpeg/ffprobe not installed")
N = 120


def _make_clip(path: Path):
    """120 frames: 0..39 at 5 fps, 40..119 at 25 fps, B-frames on."""
    src = path.parent / f".{path.stem}_src"
    src.mkdir(parents=True)
    lines = ["ffconcat version 1.0"]
    for i in range(N):
        cv2.imwrite(str(src / f"{i:04d}.png"), _pattern(i))
        lines += [f"file '{i:04d}.png'", f"duration {0.2 if i < 40 else 0.04}"]
    lines.append(f"file '{N - 1:04d}.png'")
    (src / "list.ffconcat").write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(src / "list.ffconcat"), "-fps_mode", "passthrough", "-frames:v", str(N),
                    "-enc_time_base", "1:1000", "-video_track_timescale", "1000", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-g", "30", "-bf", "2", "-crf", "10", str(path)],
                   check=True, capture_output=True)
    shutil.rmtree(src)


@pytest.fixture(scope="module")
def clip_file(tmp_path_factory):
    d = tmp_path_factory.mktemp("clip")
    _make_clip(d / "c Walk Home.mp4")
    return d / "c Walk Home.mp4"


@pytest.fixture(scope="module")
def truth(clip_file):
    cap = cv2.VideoCapture(str(clip_file))
    sigs = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        sigs.append(_sig(f))
    cap.release()
    return sigs


def _frame_of(path: Path, truth) -> int:
    s = _sig(cv2.imread(str(path)))
    return int(np.argmin([np.abs(s - t).sum() for t in truth]))


def _img(path: Path, color=(200, 40, 40), size=(64, 48)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG")


def _digest(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha1(p.read_bytes()).hexdigest() if p.is_file() else "dir"
            for p in sorted(root.rglob("*"))}


def _source(tmp_path, clip_file, name="walk"):
    """A source folder: a.jpg, b.jpg, the clip ("c Walk Home.mp4", sorted between b and c), c.jpg, d.jpg."""
    folder = tmp_path / "elsewhere" / name
    for n in ("a", "b", "c", "d"):
        _img(folder / f"{n}.jpg", color=(ord(n), 90, 120))
    shutil.copy2(clip_file, folder / clip_file.name)
    return folder


def _workdir_core(tmp_path, clip_file):
    folder = _source(tmp_path, clip_file)
    proj = Project(tmp_path / "work")
    proj.add_sources([folder])
    core = FocalPointAlignerCore(proj.core_config("walk", 64, 48))
    return proj, folder, core


def _names(core):
    return [f.name for f in core.image_files]


def _idx(core, name):
    return _names(core).index(name)


def _keyframed(core, clip):
    """Keyframes at 10 (focal 10,10 zoom 0.8), 60 and 100; Place framing; flipped left-right."""
    v = _idx(core, clip)
    core.navigate_to(v)
    core.set_video_range(v, in_frame=10, out_frame=100, work_frame=10)
    core.set_focal_point(10, 10, crop_scale=0.8, keyframe_frame=10, framing="place", place_x=0.2, place_y=0.3)
    core.add_or_update_keyframe(v, 60, 50, 30, crop_scale=1.5)
    core.add_or_update_keyframe(v, 100, 20, 40, crop_scale=1.0)
    core.apply_keyframe_place(v, 100, (0.8, 0.7))
    core.set_framing(v, trim=[2, 2, 60, 44])
    core.set_focal_point(*core.focal_points[v], flip_h=True, keyframe_frame=10)
    return v


# ---------------------------------------------------------------- pure rules

def test_section_frames_step_and_count():
    assert section_frames({"from": 24, "to": 60, "every": 12}) == [24, 36, 48, 60]
    assert section_frames({"from": 24, "to": 59, "every": 12}) == [24, 36, 48]
    assert section_frames({"from": 0, "to": 9, "count": 4}) == [0, 3, 6, 9]
    assert section_frames({"from": 0, "to": 10, "count": 4}) == [0, 3, 7, 10]
    assert section_frames({"from": 5, "to": 5, "count": 3}) == [5]
    assert section_frames({"from": 0, "to": 2, "count": 10}) == [0, 1, 2]   # never twice the same frame
    assert section_frames({"from": 60, "to": 24, "every": 12}) == [24, 36, 48, 60]


def test_holds_keep_the_clip_pace():
    # 6 frames of a 30 fps clip = 0.2 s = 12 frames at 60 fps.
    assert still_holds({"from": 0, "to": 12, "every": 6}, [0, 6, 12], 30) == [12, 12, 12]
    assert still_holds({"from": 0, "to": 10, "count": 4}, [0, 3, 7, 10], 25) == [7, 10, 7, 7]
    assert still_holds({"from": 0, "to": 9, "count": 1}, [0], 30) == [20]
    assert still_holds({"from": 0, "to": 9000, "every": 900}, [0], 30) == [600]    # clamped
    assert still_holds({"from": 0, "to": 1, "every": 1}, [0, 1], 240) == [1, 1]    # at least 1


ORDER = ["a", "b", "clip", "c", "d", "e"]


@pytest.mark.parametrize("place,position,keep,expected", [
    ("in_place", None, True, ["a", "b", "s1", "s2", "clip", "c", "d", "e"]),
    ("in_place", None, False, ["a", "b", "s1", "s2", "c", "d", "e"]),
    ("after", None, True, ["a", "b", "clip", "s1", "s2", "c", "d", "e"]),
    ("after", None, False, ["a", "b", "s1", "s2", "c", "d", "e"]),
    ("start", None, True, ["s1", "s2", "a", "b", "clip", "c", "d", "e"]),
    ("middle", None, True, ["a", "b", "clip", "s1", "s2", "c", "d", "e"]),
    ("middle", None, False, ["a", "b", "s1", "s2", "c", "d", "e"]),
    ("end", None, False, ["a", "b", "c", "d", "e", "s1", "s2"]),
    ("position", 5, True, ["a", "b", "clip", "c", "s1", "s2", "d", "e"]),
    ("position", 5, False, ["a", "b", "c", "s1", "s2", "d", "e"]),
    ("position", 99, True, ["a", "b", "clip", "c", "d", "e", "s1", "s2"]),
    ("spread", None, True, ["s1", "a", "b", "clip", "c", "d", "e", "s2"]),
])
def test_place_stills(place, position, keep, expected):
    groups = [{"names": ["s1", "s2"], "place": place, "position": position}]
    assert place_stills(ORDER, "clip", groups, keep) == expected


def test_place_stills_several_groups():
    groups = [
        {"names": ["x1", "x2", "x3"], "place": "spread"},
        {"names": ["y1"], "place": "start"},
        {"names": ["z1", "z2"], "place": "in_place"},
    ]
    # Spread over a, b, c, d, e (clip set aside): gaps 0, 2.5 → 3, 5. Same spot: sections' order.
    assert place_stills(ORDER, "clip", groups, False) == \
        ["x1", "y1", "a", "b", "z1", "z2", "c", "x2", "d", "e", "x3"]


# ---------------------------------------------------------------- on a clip

@needs_ffmpeg
def test_stills_in_a_working_directory(tmp_path, clip_file, truth):
    proj, folder, core = _workdir_core(tmp_path, clip_file)
    clip = clip_file.name
    montage_tags.edit_tags(core.sidecar_folder, [clip], add=["walk", "evening"])
    before = _digest(folder)    # tags edited on the clip are the one file a source folder gets
    v = _keyframed(core, clip)
    core.save_arrangement_slot("2", names=["d.jpg", "c.jpg", clip, "b.jpg", "a.jpg"], method="manual")
    core.recall_arrangement("original")
    fps = core.video_meta[v]["fps"]
    sections = [
        {"from": 20, "to": 60, "every": 10, "place": "after"},
        {"from": 50, "to": 110, "count": 3, "place": "end"},     # overlaps (50, 60) and leaves the trim
    ]
    got = []
    report = core.extract_stills(v, sections, keep_clip=True, progress=lambda d, t, n: got.append((d, t, n)),
                                 clip_timing=True)

    stem = "c Walk Home"
    frames = [20, 30, 40, 50, 60, 50, 80, 110]
    expected_names = [f"{stem}__f{f:05d}.jpg" for f in frames[:5]] + \
        [f"{stem}__f00050_2.jpg", f"{stem}__f00080.jpg", f"{stem}__f00110.jpg"]
    assert report["stills"] == expected_names
    assert sorted(n for _, _, n in got if n) == sorted(expected_names) and got[-1][:2] == (8, 8)
    media = core.state_folder / "media"
    for name, f in zip(expected_names, frames):
        path = media / name
        assert path.is_file()
        assert Image.open(path).format == "JPEG" and Image.open(path).size == (64, 48)   # full size
        assert _frame_of(path, truth) == f, name                                      # VFR frame n
    assert not list(media.glob(".fpa-stills-*")), "temporary folder removed"
    assert _digest(folder) == before, "the source folder is untouched"

    # Order: clip, its first section's stills right after it; the second section at the end.
    names = _names(core)
    assert names == ["a.jpg", "b.jpg", clip] + expected_names[:5] + ["c.jpg", "d.jpg"] + expected_names[5:]
    assert report["positions"] == [4, 5, 6, 7, 8, 11, 12, 13]
    assert core.current_idx == names.index(expected_names[0])
    # Arrangement slots: right after the clip.
    assert core.arrangements["original"][2:11] == [clip] + expected_names
    assert core.arrangements["2"][2:11] == [clip] + expected_names
    assert core.arrangement_active == "original"

    # Each still: the clip at that frame.
    for name, f in zip(expected_names, frames):
        i = names.index(name)
        fx, fy, cs = core.interpolate_focal_at(_idx(core, clip), f)
        assert core.focal_points[i] == pytest.approx((fx, fy))
        assert core.crop_scales[i] == pytest.approx(cs)
        assert core.framing_for(i)["framing"] == "place"
        assert (core.framing_for(i)["place_x"], core.framing_for(i)["place_y"]) == \
            pytest.approx(core.place_at(_idx(core, clip), f))
        assert core.framing_for(i)["trim"] == [2, 2, 60, 44]
        assert core.flip_h.get(i) is True and not core.flip_v.get(i)
        assert i in core.completed
    held = {n: core.hold_of(names.index(n)) for n in expected_names}
    gap = lambda g: max(1, min(600, int(np.floor(g / fps * HOLD_FPS + 0.5))))  # noqa: E731
    assert held[expected_names[0]] == gap(10) and held[expected_names[4]] == gap(10)
    assert held[expected_names[5]] == gap(30) and held[expected_names[7]] == gap(30)

    # focal_points.json: from_clip / from_frame, strict contract.
    data = json.loads(core.json_path.read_text(encoding="utf-8"))
    assert data[expected_names[6]]["from_clip"] == clip and data[expected_names[6]]["from_frame"] == 80
    assert data[expected_names[0]]["hold_frames"] == gap(10)
    assert CC.validate("fpa.focal", data, strict=True) == []

    # montage.json beside the stills: the clip's tags and the thread.
    sc = json.loads((media / "montage.json").read_text(encoding="utf-8"))
    for name in expected_names:
        assert sc["assets"][name]["tags"] == ["evening", "walk"]
        assert sc["assets"][name]["thread"] == "c_walk_home"
    assert CC.validate("montage.sidecar", str(media / "montage.json"), strict=True) == []
    assert core.tag_groups(expected_names[:1])

    # Reload: everything comes back.
    again = FocalPointAlignerCore(proj.core_config("walk", 64, 48))
    assert _names(again) == names
    for name in expected_names:
        i, j = names.index(name), _names(again).index(name)
        assert again.focal_points[j] == pytest.approx(core.focal_points[i])
        assert again.hold_of(j) == core.hold_of(i)
        a, b = again.framing_for(j), core.framing_for(i)
        assert (a["framing"], a["trim"]) == (b["framing"], b["trim"])
        assert (a["place_x"], a["place_y"]) == pytest.approx((b["place_x"], b["place_y"]), abs=1e-5)
        assert again._entry_for(j)["from_frame"] == core._entry_for(i)["from_frame"]


@needs_ffmpeg
def test_undo_stills_while_the_page_loads_one(tmp_path, clip_file, monkeypatch):
    """Windows refuses to delete a file that is open: a thumbnail stays then, a still is waited for."""
    proj, _, core = _workdir_core(tmp_path, clip_file)
    order = _names(core)
    report = core.extract_stills(_idx(core, clip_file.name), [{"from": 30, "to": 70, "every": 12, "place": "in_place"}])
    for i in range(len(core.image_files)):
        core.ensure_thumbnail(i)
    real, asked = os.unlink, []

    def unlink(path, *args, **kwargs):
        p = Path(path)
        asked.append(p.name)
        if "thumbs" in p.parts or (p.suffix == ".jpg" and asked.count(p.name) == 1):
            raise PermissionError(13, "in use")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)
    core.undo_stills(report["token"])
    monkeypatch.undo()
    assert _names(core) == order == _names(FocalPointAlignerCore(proj.core_config("walk", 64, 48)))
    assert not any((core.state_folder / "media").glob("*.jpg"))


def test_replace_with_stills_and_undo(tmp_path, clip_file):
    proj, folder, core = _workdir_core(tmp_path, clip_file)
    clip = clip_file.name
    v = _idx(core, clip)
    core.set_video_range(v, in_frame=30, out_frame=70)
    montage_tags.edit_tags(core.sidecar_folder, [clip], add=["walk"])
    before_src = _digest(folder)
    order = _names(core)
    slots = json.loads(json.dumps(core.arrangements))

    # The quick action: whole trim, In place, clip set aside.
    report = core.extract_stills(v, [{"from": 30, "to": 70, "every": 12, "place": "in_place"}], keep_clip=False)
    names = report["stills"]
    assert [n[-10:-4] for n in names] == ["f00030", "f00042", "f00054", "f00066"]
    assert _names(core) == ["a.jpg", "b.jpg"] + names + ["c.jpg", "d.jpg"]
    assert clip in core.discarded and clip in core.discarded_names()
    assert core.state_folder.joinpath("media", names[0]).is_file()
    assert not core.focal_points.get(_idx(core, names[0])), "a clip without a focal gives stills without one"
    assert core._entry_for(_idx(core, names[0]))["from_clip"] == clip
    # No Keep the clip's timing: no hold of their own, so the player's pace decides.
    assert all(core.hold_of(_idx(core, n)) is None for n in names)
    assert "hold_frames" not in core._entry_for(_idx(core, names[0]))

    core.undo_stills(report["token"])
    assert _names(core) == order
    assert core.arrangements == slots
    assert clip not in core.discarded
    assert core.current_idx == order.index(clip)
    assert (core.in_frames[core.current_idx], core.out_frames[core.current_idx]) == (30, 70)
    media = core.state_folder / "media"
    assert not any(media.glob("*.jpg")), "the stills are deleted"
    sc = json.loads((media / "montage.json").read_text(encoding="utf-8"))
    assert not set(names) & set(sc.get("assets") or {})
    assert _digest(folder) == before_src
    with pytest.raises(StillsError):
        core.undo_stills(report["token"])
    again = FocalPointAlignerCore(proj.core_config("walk", 64, 48))
    assert _names(again) == order


@needs_ffmpeg
def test_keep_clip_in_place_and_existing_thread(tmp_path, clip_file):
    _, _, core = _workdir_core(tmp_path, clip_file)
    clip = clip_file.name
    sc = montage_tags.read_sidecar(core.sidecar_folder) or {"_meta": dict(montage_tags.SIDECAR_META)}
    sc.setdefault("assets", {})[clip] = {"thread": "evening-walk", "tags": ["x"], "resolve": {"id": 1}}
    montage_tags.write_sidecar(core.sidecar_folder, sc)
    report = core.extract_stills(_idx(core, clip), [{"from": 0, "to": 3, "count": 2, "place": "in_place"}])
    assert _names(core)[2:5] == report["stills"] + [clip], "a kept clip stays right after its stills"
    media = json.loads((core.state_folder / "media" / "montage.json").read_text(encoding="utf-8"))
    for n in report["stills"]:
        assert media["assets"][n] == {"thread": "evening-walk", "tags": ["x"]}


@needs_ffmpeg
def test_spread_and_position_with_overlap(tmp_path, clip_file):
    _, _, core = _workdir_core(tmp_path, clip_file)
    clip = clip_file.name
    report = core.extract_stills(_idx(core, clip), [
        {"from": 0, "to": 20, "count": 3, "place": "spread"},
        {"from": 10, "to": 10, "every": 5, "place": "position", "position": 2},
    ], keep_clip=False)
    s = report["stills"]
    assert s[1].endswith("__f00010.jpg") and s[3].endswith("__f00010_2.jpg")
    # Spread over a, b, c, d: gaps 0, 2, 4; position 2 → before b (in the set as it was).
    assert _names(core) == [s[0], "a.jpg", s[3], "b.jpg", s[1], "c.jpg", "d.jpg", s[2]]


@needs_ffmpeg
def test_plain_folder_session_writes_beside_the_clip(tmp_path, clip_file):
    folder = _source(tmp_path, clip_file, "plain")
    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 64, "target_height": 48})
    clip = clip_file.name
    report = core.extract_stills(_idx(core, clip), [{"from": 0, "to": 24, "every": 12}], keep_clip=False)
    for n in report["stills"]:
        assert (folder / n).is_file()
    sc = json.loads((folder / "montage.json").read_text(encoding="utf-8"))
    assert sc["assets"][report["stills"][0]]["thread"] == "c_walk_home"
    assert (folder / "discarded" / clip).is_file(), "set aside as discards are in a plain folder"
    core.undo_stills(report["token"])
    assert (folder / clip).is_file() and not any((folder / n).exists() for n in report["stills"])
    assert _names(core) == ["a.jpg", "b.jpg", clip, "c.jpg", "d.jpg"]


@needs_ffmpeg
def test_limit_and_refusals_leave_nothing(tmp_path, clip_file):
    _, folder, core = _workdir_core(tmp_path, clip_file)
    clip = clip_file.name
    v = _idx(core, clip)
    order = _names(core)
    too_many = [{"from": 0, "to": 119, "every": 1}] * 2 + [{"from": 0, "to": 60, "every": 1}]
    assert sum(len(section_frames(s)) for s in too_many) > STILLS_MAX
    with pytest.raises(StillsError, match="At most 300"):
        core.extract_stills(v, too_many)
    with pytest.raises(StillsError, match="Cancelled"):
        core.extract_stills(v, [{"from": 0, "to": 50, "every": 5}], progress=lambda d, t, n: d < 3)
    with pytest.raises(StillsError):
        core.extract_stills(0, [{"from": 0, "to": 5}])   # a picture
    with pytest.raises(StillsError):
        core.extract_stills(v, [{"from": 0, "to": 5, "place": "nowhere"}])
    media = core.state_folder / "media"
    assert not media.exists() or not any(media.iterdir())
    assert _names(core) == order
    # Exactly 300 is fine.
    ok = core.extract_stills(v, [{"from": 0, "to": 119, "every": 1}] * 2 + [{"from": 0, "to": 59, "every": 1}])
    assert len(ok["stills"]) == STILLS_MAX


@needs_ffmpeg
def test_work_in_place_carries_the_stills(tmp_path, clip_file, monkeypatch):
    trash = tmp_path / "Trash"
    trash.mkdir()
    monkeypatch.setattr(aligner_core, "move_to_trash", lambda p: shutil.move(str(p), str(trash / Path(p).name)))
    folder = _source(tmp_path, clip_file, "archive")
    proj = Project(tmp_path / "work")
    proj.add_sources([folder])
    proj.set_mode("in_place")
    core = FocalPointAlignerCore(proj.core_config("archive", 64, 48))
    clip = clip_file.name
    report = core.extract_stills(_idx(core, clip), [{"from": 0, "to": 24, "every": 12}], keep_clip=False)
    core.export_in_place("landscape")
    files = sorted(p.name for p in folder.iterdir() if p.suffix == ".jpg")
    assert files == ["0000_a.jpg", "0001_b.jpg", "0002_c Walk Home__f00000.jpg", "0003_c Walk Home__f00012.jpg",
                     "0004_c Walk Home__f00024.jpg", "0005_c.jpg", "0006_d.jpg"]
    sc = json.loads((folder / "montage.json").read_text(encoding="utf-8"))
    assert sc["assets"]["0002_c Walk Home__f00000.jpg"]["thread"] == "c_walk_home"
    assert not any((core.state_folder / "media" / n).exists() for n in report["stills"])


@needs_ffmpeg
def test_api_stills_progress_and_undo(tmp_path, clip_file, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    api_app._session = None
    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "config.json")
    folder = _source(tmp_path, clip_file, "api")
    client = TestClient(api_app.app)
    r = client.post("/session", json={"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                      "target_width": 64, "target_height": 48})
    assert r.status_code == 200, r.text
    v = [im["filename"] for im in r.json()["images"]].index(clip_file.name)
    r = client.post("/video/stills", json={"index": v, "keep_clip": True,
                                           "sections": [{"from": 0, "to": 36, "every": 12, "place": "start"}]})
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert events[0]["phase"] == "start"
    assert [e["done"] for e in events if e["phase"] == "stills"] == [1, 2, 3, 4]
    last = events[-1]
    assert last["phase"] == "complete" and len(last["stills"]) == 4
    assert [im["filename"] for im in last["session"]["images"]][:4] == last["stills"]
    assert last["session"]["current_idx"] == 0
    r = client.post("/video/stills", json={"index": 0, "sections": [{"from": 0, "to": 5}]})
    assert r.status_code == 400   # a picture
    r = client.post("/video/stills", json={"index": v + 4, "sections": [{"from": 0, "to": 119, "every": 1}] * 3})
    assert "At most 300" in [json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: ")][-1]["error"]
    r = client.post("/video/stills/undo", json={"token": last["token"]})
    assert r.status_code == 200
    assert [im["filename"] for im in r.json()["images"]] == ["a.jpg", "b.jpg", clip_file.name, "c.jpg", "d.jpg"]
    assert client.post("/video/stills/undo", json={"token": last["token"]}).status_code == 400
    assert client.post("/video/stills/cancel").json() == {"ok": True}
    api_app._session = None


# ---------------------------------------------------------------- Montage reads the thread

def _montage_library():
    home = montage_home.default_home()
    lib = home / "bridge" / "library.py"
    if not lib.is_file():
        return None
    sys.path.insert(0, str(lib.parent))
    try:
        spec = importlib.util.spec_from_file_location("montage_library_for_test", lib)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:  # noqa: BLE001 - Montage not usable here: the check is skipped
        return None
    finally:
        sys.path.remove(str(lib.parent))


@needs_ffmpeg
def test_montage_reads_the_thread_as_a_tag(tmp_path, clip_file):
    lib = _montage_library()
    if lib is None:
        pytest.skip("Montage (bridge/library.py) not found")
    folder = _source(tmp_path, clip_file, "plainwalk")
    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 64, "target_height": 48})
    report = core.extract_stills(_idx(core, clip_file.name), [{"from": 0, "to": 12, "every": 12}])
    index = lib.scan([str(folder)], probe_video=False, log=lambda *a, **k: None)
    by_name = {Path(a["path"]).name: a for a in index["assets"]}
    for name in report["stills"]:
        assert "thread:c_walk_home" in by_name[name]["tags"]
