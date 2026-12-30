"""A weave from the phone app (Weave, Send to Mac) arrives whole: runs become links to their clip, clips are set
aside. The zip is made by the phone's own code (focalJson.js, weave.js) and added as Add from phone does."""

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np
import pytest

import aligner_core
from aligner_core import FocalPointAlignerCore, link_runs, run_origin
from phone_import import Ledger, add, scan
from project import Project

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_contracts import CC  # noqa: E402
from test_phone_engine import run_node  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
W, H, FRAMES = 160, 120, 60
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def _clip(path: Path, n=FRAMES):
    """Frame i is a plain grey of 20 + 3 i, so an exported frame says which one it is."""
    wr = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (W, H))
    for i in range(n):
        wr.write(np.full((H, W, 3), 20 + 3 * i, np.uint8))
    wr.release()


def weave_zip(tmp_path: Path, clip="walk.mp4", with_clip=True) -> Path:
    data = run_node("""
const NAME = %s;
const clip = { id: 'c', name: NAME, media_kind: 'video', width: 160, height: 120, fps: 30, frame_count: 60,
  in_frame: 0, out_frame: 59, work_frame: 30, crop_scale: 1,
  keyframes: [{ frame: 0, focal_x: 60, focal_y: 60, crop_scale: 1, ease: 'linear' }, { frame: 59, focal_x: 100, focal_y: 60, crop_scale: 1, ease: 'linear' }] };
const master = { ...w.copyFields(clip), id: 'm', name: NAME, weave_master: true, weave: { kind: 'master', src: 'c' } };
const run = (id, a, b, tags) => ({ ...w.runFields(clip, a, b), id, name: w.runName(NAME, a, new Set()), from_clip: NAME, tags, weave: { kind: 'run', src: 'c' } });
const st = { id: 's', name: 'still.jpg', width: 160, height: 120, focal_x: 80, focal_y: 60, from_clip: NAME, from_frame: 10, thread: 'walk' };
const items = [master, run('r1', 40, 49, ['late']), st, run('r2', 5, 5), run('r3', 0, 9)];
const order = ['r1', 's', 'r2', 'r3'];
const set = { target_width: 160, target_height: 120, order, arrangements: { original: order, 1: ['r3', 'r2', 's', 'r1'] }, arrangement_active: 'original' };
console.log(JSON.stringify({ focal: f.buildFocalPoints(set, items), side: f.buildMontageSidecar(items) }));
""" % json.dumps(clip), "f=focalJson.js", "w=weave.js")
    media = tmp_path / "made"
    media.mkdir(exist_ok=True)
    _clip(media / "clip.mp4")
    cv2.imwrite(str(media / "still.jpg"), np.full((H, W, 3), 50, np.uint8))
    path = tmp_path / "Weave.zip"
    with zipfile.ZipFile(path, "w") as zf:
        if with_clip:
            zf.write(media / "clip.mp4", f"Weave/{clip}")
        zf.write(media / "still.jpg", "Weave/still.jpg")
        zf.writestr("Weave/focal_points.json", json.dumps(data["focal"]))
        zf.writestr("Weave/montage.json", json.dumps(data["side"]))
    return path


ORDER = ["walk__run00040.mp4", "still.jpg", "walk__run00005.mp4", "walk__run00000.mp4"]


def _open(project, name) -> FocalPointAlignerCore:
    return FocalPointAlignerCore(project.core_config(name, W, H))


def _data(core):
    return json.loads(core.json_path.read_text(encoding="utf-8"))


def _is_the_clip(run: Path, clip: Path) -> bool:
    return os.path.samefile(run, clip)


def _greys(path: Path) -> list:
    cap, out = cv2.VideoCapture(str(path)), []
    while True:
        ok, frame = cap.read()
        if not ok:
            cap.release()
            return out
        out.append(float(frame.mean()))


def test_a_weave_arrives_whole(tmp_path):
    archive = weave_zip(tmp_path)
    project = Project(tmp_path / "work")
    ledger = Ledger(tmp_path / "ledger.json")
    offered = scan(None, project.workdir, None, tmp_path, ledger)
    report = add(project, [], [offered["zips"][0]["path"]], phone_folder=None, voice_folder=tmp_path / "voice",
                 downloads=tmp_path, ledger=ledger)
    assert (report["added"], report["zip_media"], report["runs"], report["skipped"], report["failed"]) == (
        ["Weave"], 2, 3, [], [])
    info = project.set_info(project.get("Weave"))
    assert info["media_count"] == 4 and info["focal_count"] == 4     # the clip itself is set aside

    core = _open(project, "Weave")
    assert [p.name for p in core.image_files] == ORDER
    clip = project.workdir / "Weave" / "walk.mp4"
    for i in (0, 2, 3):
        assert core.image_files[i].parent == project.state_dir("Weave") / "media"
        assert _is_the_clip(core.image_files[i], clip)
    assert [(core.in_frames[i], core.out_frames[i]) for i in (0, 2, 3)] == [(40, 49), (5, 5), (0, 9)]
    assert core.discarded_names() == ["walk.mp4"]
    assert core.arrangements["1"] == list(reversed(ORDER))
    assert sorted(p.name for p in (project.workdir / "Weave").iterdir()) == ["montage.json", "still.jpg", "walk.mp4"]

    # Tags of a run go beside it; what is saved still says what each run is a piece of.
    groups = core.tag_groups([ORDER[0]])
    folder = next(f for f, names in groups.items() if names)
    assert json.loads((folder / "montage.json").read_text(encoding="utf-8"))["assets"][ORDER[0]]["tags"] == ["late"]
    core.current_idx = 0
    core.set_focal_point(70, 60)
    data = _data(core)
    assert [data[n].get("from_clip") for n in ORDER] == ["walk.mp4"] * 4
    assert "from_frame" not in data[ORDER[0]] and data["still.jpg"]["from_frame"] == 10
    assert data["discarded"] == ["walk.mp4"]
    assert CC.validate("fpa.focal", data, strict=True) == []
    assert [p.name for p in _open(project, "Weave").image_files] == ORDER


def test_a_weave_in_parts_waits_for_the_last_one(tmp_path):
    """0.8.4 sends a large set in parts, 0.8.6 brings a weave's runs: together, whatever order the parts arrive in."""
    whole = weave_zip(tmp_path)
    data, name = whole.read_bytes(), "Weave at 2026-12-30 13.02.05.zip"
    whole.unlink()
    size = -(-len(data) // 4)
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    project, ledger = Project(tmp_path / "work"), Ledger(tmp_path / "ledger.json")
    look = lambda: scan(None, project.workdir, None, downloads, ledger)  # noqa: E731
    for n, missing in ((4, 1), (1, 2), (3, 2)):
        (downloads / f"{name}.{n:03d}").write_bytes(data[(n - 1) * size:n * size])
        found = look()
        assert found["zips"] == [] and f"part {missing} is missing" in found["problems"][0]
    (downloads / f"{name}.002").write_bytes(data[size:2 * size])
    found = look()
    assert found["problems"] == [] and [z["name"] for z in found["zips"]] == ["Weave"]
    report = add(project, [], [found["zips"][0]["path"]], phone_folder=None, voice_folder=tmp_path / "voice",
                 downloads=downloads, ledger=ledger)
    assert (report["added"], report["zip_media"], report["runs"], report["failed"]) == (["Weave"], 2, 3, [])
    core = _open(project, "Weave")
    assert [p.name for p in core.image_files] == ORDER
    assert [(core.in_frames[i], core.out_frames[i]) for i in (0, 2, 3)] == [(40, 49), (5, 5), (0, 9)]
    (downloads / f"{name}.003").write_bytes(data[2 * size:3 * size])     # sent once more
    assert look()["zips"] == [], "offered once"


@needs_ffmpeg
def test_a_weave_exports_the_runs_own_frames(tmp_path):
    project = Project(tmp_path / "work")
    project.import_archive(weave_zip(tmp_path))
    core = _open(project, "Weave")
    errors = []
    core.export_aligned(core.output_folder, progress_callback=lambda *a, **k: errors.append((a, k)) if k.get("error") else None)
    out = Path(core.output_folder)
    assert sorted(p.name for p in out.iterdir() if p.suffix in (".mp4", ".jpg")) == [
        "0000.mp4", "0001.jpg", "0002.mp4", "0003.mp4"], errors
    clip = _greys(project.workdir / "Weave" / "walk.mp4")
    for name, first, count in (("0000.mp4", 40, 10), ("0002.mp4", 5, 1), ("0003.mp4", 0, 10)):
        # Neighbouring frames are 3 apart, so a slip of one frame shows.
        assert _greys(out / name) == pytest.approx(clip[first:first + count], abs=1.2), name


def test_runs_are_linked_when_a_set_is_opened(tmp_path):
    """Sets added before runs were linked (saved since, too), and links lost on the way to another computer."""
    project = Project(tmp_path / "work")
    project.import_archive(weave_zip(tmp_path))
    media = project.state_dir("Weave") / "media"
    shutil.rmtree(media)
    old = pytest.MonkeyPatch()
    old.setattr(aligner_core, "link_runs", lambda *a: {"linked": [], "missing": []})
    core = _open(project, "Weave")
    old.undo()
    assert [p.name for p in core.image_files] == ["still.jpg"]
    core.set_focal_point(20, 20)     # saved without the runs
    core = _open(project, "Weave")
    assert [p.name for p in core.image_files] == ORDER and core.in_frames[0] == 40


def test_a_disk_without_links_gets_copies_while_there_is_room(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise OSError("no links here")
    monkeypatch.setattr(aligner_core.os, "symlink", refuse)
    monkeypatch.setattr(aligner_core.os, "link", refuse)
    project = Project(tmp_path / "work")
    report = {}
    project.import_archive(weave_zip(tmp_path), report=report)
    media = project.state_dir("Weave") / "media"
    clip = project.workdir / "Weave" / "walk.mp4"
    assert report["runs"] == 3 and (media / ORDER[0]).read_bytes() == clip.read_bytes()
    assert not _is_the_clip(media / ORDER[0], clip)

    usage = shutil.disk_usage(tmp_path)
    other = Project(tmp_path / "full")
    archive = tmp_path / "Weave.zip"
    monkeypatch.setattr(aligner_core.shutil, "disk_usage", lambda p: usage._replace(free=100 << 20))
    report = {}
    other.import_archive(archive, report=report)
    assert report["runs"] == 0 and sorted(report["skipped"]) == sorted(n for n in ORDER if "run" in n)
    assert [p.name for p in _open(other, "Weave").image_files] == ["still.jpg"]


def test_a_run_without_its_clip_is_reported_and_kept_in_the_file(tmp_path):
    project = Project(tmp_path / "work")
    report = {}
    project.import_archive(weave_zip(tmp_path, with_clip=False), report=report)
    assert report["runs"] == 0 and len(report["skipped"]) == 3
    core = _open(project, "Weave")
    assert [p.name for p in core.image_files] == ["still.jpg"]
    core.set_focal_point(20, 20)
    assert _data(core)[ORDER[0]]["from_clip"] == "walk.mp4"
    # The clip arrives later: the runs take their places.
    shutil.copy(tmp_path / "made" / "clip.mp4", project.workdir / "Weave" / "walk.mp4")
    assert [p.name for p in _open(project, "Weave").image_files] == ORDER


def test_a_clip_whose_name_was_written_on_a_mac(tmp_path):
    import unicodedata
    nfd = unicodedata.normalize("NFD", "Grüße.mp4")
    archive = weave_zip(tmp_path, clip=nfd)
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(tmp_path / "Other.zip", "w") as out:
        for i in src.infolist():     # the file is spelled the other way
            out.writestr(unicodedata.normalize("NFC", i.filename), src.read(i))
    project = Project(tmp_path / "work")
    report = {}
    project.import_archive(tmp_path / "Other.zip", report=report)
    assert report["runs"] == 3
    assert len(_open(project, "Weave").image_files) == 4


@pytest.mark.parametrize("name", ["../out.mp4", "..\\out.mp4", "/out.mp4", "C:out.mp4", "a/b.mp4", ".hidden.mp4", "run.exe"])
def test_only_plain_file_names_become_links(tmp_path, name):
    media, extra = tmp_path / "in" / "media", tmp_path / "in" / "extra"
    media.mkdir(parents=True)
    _clip(media / "walk.mp4", 2)
    before = {str(p) for p in tmp_path.rglob("*")}
    out = link_runs(media, extra, {name: {"media_kind": "video", "from_clip": "walk.mp4"}})
    assert out["linked"] == []
    assert {str(p) for p in tmp_path.rglob("*")} == before


def test_a_clip_from_outside_the_folder_is_not_linked(tmp_path):
    media = tmp_path / "in" / "media"
    media.mkdir(parents=True)
    _clip(tmp_path / "secret.mp4", 2)
    for clip in ("../../secret.mp4", str(tmp_path / "secret.mp4")):
        out = link_runs(media, tmp_path / "extra", {"run.mp4": {"media_kind": "video", "from_clip": clip}})
        assert out == {"linked": [], "missing": ["run.mp4"]}


@needs_ffmpeg
def test_duplicate_and_split_of_a_run(tmp_path):
    project = Project(tmp_path / "work")
    project.import_archive(weave_zip(tmp_path))
    core = _open(project, "Weave")
    core.current_idx = 0
    assert core.duplicate_current()[0]
    ok, why = core.split_video_at(4, 4)      # walk__run00000, frames 0-9
    assert ok, why
    data = _data(core)
    dup, part = core.image_files[1].name, core.image_files[5].name
    assert run_origin(data[dup]) == {"from_clip": "walk.mp4"}
    assert run_origin(data[part]) == {"from_clip": "walk.mp4", "from_frame": 5}     # its file starts later
    assert (data[part]["in_frame"], data[part]["out_frame"]) == (0, 4)     # frames 5-9 of the clip, not up to its end
    assert CC.validate("fpa.focal", data, strict=True) == []


@needs_ffmpeg
def test_work_in_place_with_a_weave(tmp_path, monkeypatch):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    monkeypatch.setattr(aligner_core, "move_to_trash", lambda p: shutil.move(str(p), str(bin_ / Path(p).name)))
    project = Project(tmp_path / "work")
    project.import_archive(weave_zip(tmp_path))
    project.set_mode("in_place")
    core = _open(project, "Weave")
    core.export_in_place()
    left = sorted(p.name for p in (project.workdir / "Weave").iterdir() if p.suffix != ".json")
    assert left == ["0000_walk__run00040.mp4", "0001_still.jpg", "0002_walk__run00005.mp4", "0003_walk__run00000.mp4"]
    assert (bin_ / "walk.mp4").is_file()     # the whole clip was set aside: it goes to the Trash like any other
    assert cv2.VideoCapture(str(bin_ / "walk.mp4")).get(cv2.CAP_PROP_FRAME_COUNT) == FRAMES
    assert len(_open(project, "Weave").image_files) == 4


def test_the_status_line_counts_the_runs():
    out = subprocess.run(
        ["node", "--input-type=module", "-e",
         f"import {{ phoneAddMessage as m }} from {json.dumps((ROOT / 'web' / 'src' / 'phoneAdd.js').as_uri())};"
         "const r = { added: ['Weave'], photos: 0, clips: 0, zip_media: 3 };"
         "console.log(m({ ...r, runs: 4 }).info + '|' + m({ ...r, runs: 0 }).info)"],
        capture_output=True, encoding="utf-8", check=True).stdout.strip()
    assert out == ("Added Weave from the phone: 3 files, 4 runs from its clips|"
                   "Added Weave from the phone: 3 files")
