"""Duplicates made in the phone app (Duplicate, Send to Mac): a clip is sent once and its duplicates become links to
it; a photo is sent for each. The zip's contents are decided by the phone's own code (packPlan in focalJson.js)."""

import json
import os
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np

from phone_import import Ledger, add, scan
from project import Project

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_contracts import CC  # noqa: E402
from test_phone_engine import run_node  # noqa: E402
from test_phone_weave import H, W, _clip, _data, _open  # noqa: E402

ITEMS = """
const clip = (id, name, more) => ({ id, name, media_kind: 'video', width: 160, height: 120, fps: 30, frame_count: 60,
  in_frame: 0, out_frame: 59, work_frame: 30, crop_scale: 1, ...more });
const photo = (id, name, x, more) => ({ id, name, width: 160, height: 120, focal_x: x, focal_y: 60, crop_scale: 1, ...more });
"""


def test_names_are_the_desktops():
    assert run_node("""
console.log(JSON.stringify([f.duplicateName('a.jpg', []), f.duplicateName('a.jpg', ['a.jpg', 'a__dup.jpg']),
  f.duplicateName('a', ['a__dup', 'a__dup2']), f.duplicateName('e\\u0301.jpg', ['\\u00e9__dup.jpg'])]));
""", "f=focalJson.js") == ["a__dup.jpg", "a__dup2.jpg", "a__dup3", "e\u0301__dup2.jpg"]


def test_what_is_sent():
    out = run_node(ITEMS + """
const show = (items) => { const r = f.packPlan(items); return [r.files.map((it) => it.name), r.items.map((it) => it.from_clip || null)] };
console.log(JSON.stringify([
  show([clip('b', 'c__dup.mp4', { file_id: 'a' }), clip('a', 'c.mp4'), photo('p', 'p.jpg', 1), photo('q', 'p__dup.jpg', 2, { file_id: 'p' })]),
  show([clip('b', 'c__dup.mp4', { file_id: 'a' }), clip('d', 'c__dup2.mp4', { file_id: 'a' })]),            // the original was removed
  show([clip('r', 'c__run00005.mp4', { file_id: 'a', from_clip: 'c.mp4', weave: { kind: 'run' } }),
    clip('s', 'c__run00005__dup.mp4', { file_id: 'a', from_clip: 'c.mp4' }), clip('m', 'c.mp4', { file_id: 'a', weave_master: true })]),
  show([clip('s', 'c__run00005__dup.mp4', { file_id: 'a', from_clip: 'c.mp4' })]),                          // its run and clip are gone
  show([photo('p', 'still.jpg', 1, { from_clip: 'c.mp4', from_frame: 3 }), photo('q', 'still__dup.jpg', 2, { file_id: 'p', from_clip: 'c.mp4', from_frame: 3 })]),
]));
""", "f=focalJson.js")
    assert out == [
        [["c.mp4", "p.jpg", "p__dup.jpg"], ["c.mp4", None, None, None]],
        [["c__dup.mp4"], [None, "c__dup.mp4"]],
        [["c.mp4"], ["c.mp4", "c.mp4", None]],
        [["c__run00005__dup.mp4"], [None]],
        [["still.jpg", "still__dup.jpg"], ["c.mp4", "c.mp4"]],
    ]


def test_a_weave_keeps_a_duplicate_as_it_is():
    out = run_node(ITEMS + """
const src = clip('a', 'c.mp4');
const items = new Map([clip('r', 'c__run00005.mp4', { file_id: 'a', from_clip: 'c.mp4', in_frame: 5, out_frame: 9, weave: { kind: 'run', src: 'a' } }),
  clip('s', 'c__run00005__dup.mp4', { file_id: 'a', from_clip: 'c.mp4', in_frame: 7, out_frame: 8 }),
  clip('m', 'c.mp4', { file_id: 'a', weave_master: true, weave: { kind: 'master', src: 'a' } })].map((it) => [it.id, it]));
const picks = w.picksFromItems(['r', 's'], items, {});
const plan = w.weavePlan(picks, items, (id) => (id === 'a' ? src : null), () => 'new');
const later = w.weavePlan(picks.slice(1), items, (id) => (id === 'a' ? src : null), () => 'new');   // the run taken out
console.log(JSON.stringify([picks.map((p) => p.kind), plan.order, plan.drop, plan.patch, later.order, later.drop]));
""", "w=weave.js")
    assert out == [["run", "item"], ["r", "s"], [], [], ["s"], ["r", "m"]]


def test_duplicates_arrive_on_the_computer(tmp_path):
    data = run_node(ITEMS + """
const key = (x) => [{ frame: 0, focal_x: x, focal_y: 60, crop_scale: 1, ease: 'linear' }];
const items = [clip('a', 'walk.mp4', { focal_x: 40, focal_y: 60, keyframes: key(40) }), photo('p', 'pic.jpg', 50),
  clip('b', 'walk__dup.mp4', { file_id: 'a', in_frame: 10, out_frame: 19, work_frame: 12, focal_x: 90, focal_y: 60, tags: ['late'],
    keyframes: [{ frame: 10, focal_x: 90, focal_y: 60, crop_scale: 1, ease: 'linear' }] }), photo('q', 'pic__dup.jpg', 110, { file_id: 'p' })];
const order = ['a', 'b', 'p', 'q'];
const set = { target_width: 160, target_height: 120, order, arrangements: { original: order }, arrangement_active: 'original' };
const plan = f.packPlan(items);
console.log(JSON.stringify({ files: plan.files.map((it) => it.name), focal: f.buildFocalPoints(set, plan.items), side: f.buildMontageSidecar(plan.items) }));
""", "f=focalJson.js")
    assert CC.validate("fpa.focal", data["focal"]) == []
    _clip(tmp_path / "clip.mp4")
    cv2.imwrite(str(tmp_path / "pic.jpg"), np.full((H, W, 3), 50, np.uint8))
    with zipfile.ZipFile(tmp_path / "Twice.zip", "w") as zf:
        for name in data["files"]:
            zf.write(tmp_path / ("clip.mp4" if name.endswith(".mp4") else "pic.jpg"), f"Twice/{name}")
        zf.writestr("Twice/focal_points.json", json.dumps(data["focal"]))
        zf.writestr("Twice/montage.json", json.dumps(data["side"]))
    project, ledger = Project(tmp_path / "work"), Ledger(tmp_path / "ledger.json")
    archive = scan(None, project.workdir, None, tmp_path, ledger)["zips"][0]["path"]
    report = add(project, [], [archive], phone_folder=None, voice_folder=tmp_path / "voice", downloads=tmp_path, ledger=ledger)
    assert (report["added"], report["zip_media"], report["skipped"], report["failed"]) == (["Twice"], 3, [], [])

    names = ["walk.mp4", "walk__dup.mp4", "pic.jpg", "pic__dup.jpg"]
    core = _open(project, "Twice")
    assert [p.name for p in core.image_files] == names
    assert os.path.samefile(core.image_files[0], core.image_files[1])
    assert (core.in_frames[1], core.out_frames[1]) == (10, 19) and (core.in_frames[0], core.out_frames[0]) == (0, 59)
    assert [core.focal_points[i][0] for i in range(4)] == [40, 90, 50, 110]

    # The clip set aside: its duplicate still has its frames, also after opening the set again.
    core.current_idx = 0
    core.discard_current()
    for one in (core, _open(project, "Twice")):
        assert [p.name for p in one.image_files] == names[1:]
        ok, frame = cv2.VideoCapture(str(one.image_files[0])).read()
        assert ok and frame.shape == (H, W, 3)
    assert _data(core)["walk__dup.mp4"]["in_frame"] == 10
