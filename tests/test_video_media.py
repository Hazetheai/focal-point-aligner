"""Video media discovery, frame extract, trim/split, and aligned MP4 export."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

import aligner_core
from aligner_core import (
    FocalPointAlignerCore,
    MEDIA_EXTENSIONS,
    VIDEO_EXTENSIONS,
    extract_video_frame,
    ffmpeg_available,
    place_preset_crop_scale,
    probe_video_meta,
)
from batch import BatchManager, MEDIA_EXTENSIONS as BATCH_MEDIA


def _write_jpg(path: Path, color=(40, 80, 120), size=(64, 48)):
    img = np.zeros((size[1], size[0], 3), dtype=np.uint8)
    img[:] = color
    cv2.imwrite(str(path), img)


def _write_video(path: Path, frames=10, w=64, h=48, fps=10):
    """Create a short synthetic MP4 via OpenCV (mp4v)."""
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, float(fps), (w, h))
    assert writer.isOpened(), "VideoWriter failed to open"
    for i in range(frames):
        frame = np.full((h, w, 3), (i * 20) % 255, dtype=np.uint8)
        # Distinct marker pixel for frame identity checks
        frame[0, 0] = (i, 0, 255 - i)
        writer.write(frame)
    writer.release()
    assert path.is_file() and path.stat().st_size > 0


@pytest.fixture
def mixed_folder(tmp_path):
    d = tmp_path / "mix"
    d.mkdir()
    _write_jpg(d / "a.jpg", (10, 20, 30))
    _write_video(d / "clip.mp4", frames=12, fps=10)
    _write_jpg(d / "b.png", (50, 60, 70), size=(80, 60))
    return d


def test_media_extensions_include_video():
    assert ".mp4" in VIDEO_EXTENSIONS
    assert ".mp4" in MEDIA_EXTENSIONS
    assert ".mp4" in BATCH_MEDIA
    assert ".jpg" in MEDIA_EXTENSIONS


def test_discovery_mix(mixed_folder, tmp_path):
    out = tmp_path / "out"
    core = FocalPointAlignerCore({
        "input_folder": str(mixed_folder),
        "output_folder": str(out),
        "target_width": 64,
        "target_height": 48,
    })
    names = [f.name for f in core.image_files]
    assert "a.jpg" in names
    assert "clip.mp4" in names
    assert "b.png" in names
    assert core.total_images == 3

    snap = core.session_snapshot()
    kinds = {im["filename"]: im["media_kind"] for im in snap["images"]}
    assert kinds["a.jpg"] == "image"
    assert kinds["clip.mp4"] == "video"
    assert kinds["b.png"] == "image"

    vid = next(im for im in snap["images"] if im["filename"] == "clip.mp4")
    assert vid["frame_count"] >= 1
    assert vid["fps"] > 0
    assert vid["in_frame"] == 0
    assert vid["out_frame"] == vid["frame_count"] - 1
    assert 0 <= vid["work_frame"] <= vid["out_frame"]


def test_batch_sees_videos(tmp_path):
    root = tmp_path / "root"
    sub = root / "folder"
    sub.mkdir(parents=True)
    _write_video(sub / "only.mp4", frames=5)
    bm = BatchManager(root)
    folders = bm.discover_subfolders()
    assert any(f.name == "folder" for f in folders)


def test_json_video_fields(mixed_folder, tmp_path):
    out = tmp_path / "out"
    core = FocalPointAlignerCore({
        "input_folder": str(mixed_folder),
        "output_folder": str(out),
        "target_width": 64,
        "target_height": 48,
    })
    vidx = next(i for i, f in enumerate(core.image_files) if f.suffix.lower() == ".mp4")
    core.navigate_to(vidx)
    core.set_focal_point(10, 12)
    assert core.set_video_range(vidx, in_frame=1, out_frame=5, work_frame=3)

    data = json.loads(core.json_path.read_text())
    entry = data["clip.mp4"]
    assert entry["in_frame"] == 1
    assert entry["out_frame"] == 5
    assert entry["work_frame"] == 3
    assert entry["focal_x"] == 10
    assert entry["media_kind"] == "video"

    core2 = FocalPointAlignerCore({
        "input_folder": str(mixed_folder),
        "output_folder": str(out),
        "target_width": 64,
        "target_height": 48,
    })
    vidx2 = next(i for i, f in enumerate(core2.image_files) if f.suffix.lower() == ".mp4")
    assert core2.in_frames[vidx2] == 1
    assert core2.out_frames[vidx2] == 5
    assert core2.work_frames[vidx2] == 3


def test_extract_video_frame(mixed_folder):
    path = mixed_folder / "clip.mp4"
    meta = probe_video_meta(path)
    assert meta is not None
    frame0 = extract_video_frame(path, 0)
    frame3 = extract_video_frame(path, 3)
    assert frame0 is not None and frame0.ndim == 3
    assert frame3 is not None
    # Marker pixel differs across frames when seek works
    assert frame0.shape[0] == meta["height"]
    assert frame0.shape[1] == meta["width"]


def test_load_media_uses_work_frame(mixed_folder, tmp_path):
    core = FocalPointAlignerCore({
        "input_folder": str(mixed_folder),
        "output_folder": str(tmp_path / "out"),
        "target_width": 64,
        "target_height": 48,
    })
    vidx = next(i for i, f in enumerate(core.image_files) if f.suffix.lower() == ".mp4")
    core.set_video_range(vidx, work_frame=2)
    img = core.load_media_bgr(vidx)
    assert img is not None
    jpeg = core.ensure_frame_jpeg(vidx, frame_idx=2)
    assert jpeg is not None and jpeg.exists()


def test_trim_fields_only(mixed_folder, tmp_path):
    core = FocalPointAlignerCore({
        "input_folder": str(mixed_folder),
        "output_folder": str(tmp_path / "out"),
        "target_width": 64,
        "target_height": 48,
    })
    vidx = next(i for i, f in enumerate(core.image_files) if f.suffix.lower() == ".mp4")
    before = len(core.image_files)
    core.set_video_range(vidx, out_frame=4, work_frame=4)
    assert len(core.image_files) == before
    assert core.out_frames[vidx] == 4


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
def test_split_increases_file_count(mixed_folder, tmp_path):
    core = FocalPointAlignerCore({
        "input_folder": str(mixed_folder),
        "output_folder": str(tmp_path / "out"),
        "target_width": 64,
        "target_height": 48,
    })
    vidx = next(i for i, f in enumerate(core.image_files) if f.suffix.lower() == ".mp4")
    before = len(core.image_files)
    core.set_video_range(vidx, out_frame=3, work_frame=3)
    ok, err = core.split_video_at(vidx, 3)
    assert ok, err
    assert len(core.image_files) == before + 1
    part = core.image_files[vidx + 1]
    assert "__part" in part.stem
    assert core.out_frames[vidx] == 3


def test_split_stubs_without_ffmpeg(mixed_folder, tmp_path, monkeypatch):
    core = FocalPointAlignerCore({
        "input_folder": str(mixed_folder),
        "output_folder": str(tmp_path / "out"),
        "target_width": 64,
        "target_height": 48,
    })
    monkeypatch.setattr("aligner_core.ffmpeg_available", lambda: False)
    vidx = next(i for i, f in enumerate(core.image_files) if f.suffix.lower() == ".mp4")
    ok, err = core.split_video_at(vidx, 2)
    assert not ok
    assert "ffmpeg" in (err or "").lower()


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
def test_export_mp4(mixed_folder, tmp_path):
    out = tmp_path / "aligned"
    core = FocalPointAlignerCore({
        "input_folder": str(mixed_folder),
        "output_folder": str(out),
        "target_width": 64,
        "target_height": 48,
    })
    for i, f in enumerate(core.image_files):
        core.navigate_to(i)
        w, h = core.image_dimensions[i]
        core.set_focal_point(w / 2, h / 2)
        if core.is_video(i):
            core.set_video_range(i, in_frame=0, out_frame=min(3, core.video_meta[i]["frame_count"] - 1))

    exported = core.export_aligned(out, orientation="landscape")
    assert exported >= 1
    mp4s = list(out.glob("*.mp4"))
    jpgs = list(out.glob("*.jpg"))
    assert mp4s, "expected at least one aligned mp4"
    assert jpgs, "expected aligned jpegs for stills"
    assert mp4s[0].stat().st_size > 0


def test_export_reports_missing_ffmpeg(mixed_folder, tmp_path, monkeypatch):
    out = tmp_path / "aligned"
    core = FocalPointAlignerCore({
        "input_folder": str(mixed_folder),
        "output_folder": str(out),
        "target_width": 64,
        "target_height": 48,
    })
    vidx = next(i for i, f in enumerate(core.image_files) if f.suffix.lower() == ".mp4")
    core.navigate_to(vidx)
    core.set_focal_point(10, 10)
    monkeypatch.setattr("aligner_core.ffmpeg_available", lambda: False)
    errors = []

    def progress(done, tot, name, error=None):
        if error:
            errors.append(error)

    exported = core.export_aligned(out, progress_callback=progress)
    # Still images may still export; video should error
    assert errors
    assert any("ffmpeg" in e.lower() for e in errors)


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
def test_export_place_video_is_hap_alpha(tmp_path):
    import subprocess

    src = tmp_path / "v"
    src.mkdir()
    _write_video(src / "clip.mp4", frames=8, w=64, h=48, fps=10)
    out = tmp_path / "aligned"
    core = FocalPointAlignerCore({
        "input_folder": str(src), "output_folder": str(out),
        "target_width": 128, "target_height": 72,
    })
    core.navigate_to(0)
    # 1:1 scale, focal at the clip center placed at a quarter: right side of the canvas stays clear.
    cs = place_preset_crop_scale("1:1", 64, 48, 128, 72)
    core.set_focal_point(32, 24, crop_scale=cs, framing="place", place_x=0.25, place_y=0.5)
    core.set_video_range(0, in_frame=0, out_frame=3)
    assert core.export_aligned(out, orientation="landscape") == 1
    mov = out / "0000.mov"
    assert mov.is_file() and not (out / "0000.mp4").exists()

    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_name,codec_tag_string,width,height,nb_frames", "-of", "json", str(mov)],
        capture_output=True, text=True, check=True).stdout)["streams"][0]
    assert probe["codec_name"] == "hap"
    assert probe["codec_tag_string"] == "Hap5"            # HAP Alpha
    assert (probe["width"], probe["height"]) == (128, 72)

    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(mov), "-frames:v", "1", "-f", "rawvideo",
         "-pix_fmt", "rgba", "-"], capture_output=True, check=True).stdout
    frame = np.frombuffer(raw, dtype=np.uint8).reshape(72, 128, 4)
    assert frame[:, 70:, 3].max() == 0          # clear right of the picture (it spans x 0..64)
    assert frame[20:50, 10:50, 3].min() > 200   # picture is opaque


def test_moving_a_clip_takes_its_trim_and_keyframes_along(mixed_folder, tmp_path):
    """/shift and the CLI's move-image left them at the old position: on another clip."""
    core = FocalPointAlignerCore({"input_folder": str(mixed_folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 160, "target_height": 90})
    vid = next(i for i in range(core.total_images) if core.is_video(i))
    name = core.image_files[vid].name
    core.navigate_to(vid)
    core.set_video_range(vid, in_frame=2, out_frame=5)
    core.set_focal_point(20, 20)
    want = (2, 5, core.keyframes_for(vid), core.video_meta[vid])

    def now():
        i = [f.name for f in core.image_files].index(name)
        return core.in_frames.get(i), core.out_frames.get(i), core.keyframes_for(i), core.video_meta.get(i)

    last = core.total_images - 1
    core.move_image(vid, 0 if vid else last)
    assert now() == want
    core.move_image([f.name for f in core.image_files].index(name), last)
    core.navigate_to(last)
    core.shift_current(-1)
    assert now() == want


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *map(str, args)], check=True, capture_output=True)


def _frames(path):
    cap = cv2.VideoCapture(str(path))
    out = []
    while True:
        ok, frame = cap.read()
        if not ok:
            return out
        out.append(frame)


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
@pytest.mark.parametrize("name", ["trimmed.mov", "vfr.webm"])
def test_clip_ends_with_its_last_frame(tmp_path, name):
    """A clip trimmed on the phone or in QuickTime keeps the cut frames in the file, and a WebM only has
    a guess: the frames that do not exist were offered in the trim and exported as black."""
    folder = tmp_path / "clips"
    folder.mkdir()
    grey = "color=gray:s=160x120:r=30:d=4"
    if name == "trimmed.mov":
        _ffmpeg("-f", "lavfi", "-i", grey, "-g", 30, "-c:v", "libx264", "-pix_fmt", "yuv420p", tmp_path / "a.mp4")
        _ffmpeg("-ss", 1.5, "-i", tmp_path / "a.mp4", "-c", "copy", folder / name)
        real, seconds = 75, 2.5
    else:
        _ffmpeg("-f", "lavfi", "-i", grey, "-vf", "select='not(mod(n,3))+lt(n,40)'", "-fps_mode", "vfr",
                "-c:v", "libvpx", folder / name)
        real, seconds = 66, 4.0
    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 80, "target_height": 60})
    assert core.video_meta[0]["frame_count"] == real and core.out_frames[0] == real - 1
    core.set_focal_point(80, 60)
    assert core.export_aligned(core.output_folder) == 1
    frames = _frames(core.output_folder / "0000.mp4")
    assert len(frames) == real
    assert min(f.mean() for f in frames) > 100, "no black frames"
    assert probe_video_meta(core.output_folder / "0000.mp4")["duration_ms"] == pytest.approx(seconds * 1000, abs=60)


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
def test_clip_cut_just_after_a_keyframe_is_exported(tmp_path):
    """Three hidden frames at the start pass for rounding in the header: the export stopped with "Only 38 of 41
    frames could be read"."""
    folder = tmp_path / "clips"
    folder.mkdir()
    _ffmpeg("-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=3", "-g", 30, "-c:v", "libx264", "-pix_fmt", "yuv420p",
            tmp_path / "a.mp4")
    _ffmpeg("-ss", 1.1, "-i", tmp_path / "a.mp4", "-c", "copy", "-t", 1.2, folder / "cut.mov")
    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 80, "target_height": 60})
    core.set_focal_point(160, 90)
    assert core.export_aligned(core.output_folder) == 1
    assert len(_frames(core.output_folder / "0000.mp4")) == core.video_meta[0]["frame_count"] == 38


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
@pytest.mark.parametrize("framing", ["fill", "place"])
def test_damaged_clip_is_an_error_not_a_black_clip(tmp_path, monkeypatch, framing):
    """Its header is whole, its pictures are not (a copy that stopped): the export was black and counted
    as done, and Work in place moved the original to the Trash."""
    folder = tmp_path / "clips"
    folder.mkdir()
    clip = folder / "a.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc=s=160x120:r=30:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", clip)
    data = clip.read_bytes()
    start, end = data.index(b"mdat") + 4, data.index(b"moov")
    clip.write_bytes(data[:start] + bytes(end - start - 4) + data[end - 4:])
    trashed = []
    config = {"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
              "target_width": 80, "target_height": 60}
    core = FocalPointAlignerCore(config)
    core.set_focal_point(80, 60, framing=framing)
    errors = []
    n = core.export_aligned(core.output_folder, progress_callback=lambda *a, error=None: errors.append(error))
    assert n == 0 and any(errors)
    assert list(core.output_folder.iterdir()) == [], "no half clip left"
    core = FocalPointAlignerCore({**config, "export_mode": "in_place"})
    report = core.export_in_place(trash=trashed.append)
    assert report["exported"] == 0 and report["errors"] and trashed == []
    assert (folder / "0000_a.mp4").is_file()


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
def test_10_bit_clip_is_read_by_seeking(tmp_path, monkeypatch):
    """iPhone HDR and ProRes: every frame was decoded from the start of the clip with OpenCV."""
    clip = tmp_path / "ten.mov"
    _ffmpeg("-f", "lavfi", "-i", "testsrc=s=160x120:r=30:d=1", "-c:v", "prores_ks", "-pix_fmt", "yuv422p10le", clip)
    monkeypatch.setattr(aligner_core, "iter_video_frames_opencv", lambda *a: iter(()))
    frame = extract_video_frame(clip, 20)
    assert frame is not None and frame.dtype == np.uint8 and frame.shape == (120, 160, 3)


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
@pytest.mark.parametrize("tagged", [True, False])
@pytest.mark.parametrize("target", [(1280, 720), (320, 180)])
def test_clip_export_keeps_its_colours(tmp_path, tagged, target):
    """An HD clip's export was written with the SD colour matrix and did not say so: greens came out
    darker than in Preview and in the original."""
    folder = tmp_path / "clips"
    folder.mkdir()
    vf = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p" + ("" if tagged else ",setparams=colorspace=unknown")
    _ffmpeg("-f", "lavfi", "-i", "color=0x64B43C:s=1280x720:r=10:d=0.5", "-vf", vf,
            *(["-colorspace", "bt709"] if tagged else []), "-c:v", "libx264", folder / "a.mp4")

    def shown(path, matrix):
        """What a player that takes the clip for ``matrix`` shows."""
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale=in_color_matrix={matrix}",
                              "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True).stdout
        return np.frombuffer(raw[:3], np.uint8).astype(int)

    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": target[0], "target_height": target[1]})
    core.set_focal_point(640, 360)
    core.export_aligned(core.output_folder)
    out = core.output_folder / "0000.mp4"
    original = shown(folder / "a.mp4", "bt709")
    says = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=color_space", "-of", "csv=p=0", str(out)],
                          capture_output=True, text=True).stdout.strip()
    assert says == ("bt709" if target[0] == 1280 else "smpte170m")
    assert abs(shown(out, says) - original).max() <= 4
    assert abs(extract_video_frame(folder / "a.mp4", 0)[5, 5][::-1].astype(int) - original).max() <= 4


@pytest.mark.skipif(not ffmpeg_available(), reason="ffmpeg not on PATH")
@pytest.mark.parametrize("matrix,size,full", [("bt709", (1280, 720), False), ("bt709", (1280, 720), True),
                                              ("smpte170m", (720, 480), False)])
def test_clip_colours_are_exact_and_tagged(tmp_path, matrix, size, full):
    """Every conversion rounded down: a grey 92 was 90 in Preview and a little less in the export. And the export
    did not say which primaries and transfer it has."""
    w, h = size
    # Y'CbCr of white, greys, a dark, a middle and a light skin tone, red, green, blue
    patches = [(235, 128, 128), (95, 128, 128), (30, 128, 128), (70, 117, 144), (139, 92, 159), (187, 93, 151),
               (63, 102, 240), (173, 42, 26), (32, 240, 118), (149, 83, 98)]
    step = w // len(patches)
    planes = [np.zeros((h, w), np.uint8), np.zeros((h // 2, w // 2), np.uint8), np.zeros((h // 2, w // 2), np.uint8)]
    for i, patch in enumerate(patches):
        for plane, value, s in zip(planes, patch, (step, step // 2, step // 2)):
            plane[:, i * s:] = value
    folder = tmp_path / "clips"
    folder.mkdir()
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r", "10",
                    "-i", "-", "-vf", f"setparams=range={'pc' if full else 'tv'}:colorspace={matrix}",
                    "-c:v", "libx264", "-qp", "0", str(folder / "a.mp4")],
                   input=b"".join(p.tobytes() for p in planes) * 3, check=True, capture_output=True)

    def rgb(yuv, full=False):
        kr, kb = (0.2126, 0.0722) if matrix == "bt709" else (0.299, 0.114)
        y, cb, cr = (np.array(yuv, float) - (0 if full else 16, 128, 128)) / ((255,) * 3 if full else (219, 224, 224))
        r, b = y + 2 * (1 - kr) * cr, y + 2 * (1 - kb) * cb
        return np.clip(np.array([r, (y - kr * r - kb * b) / (1 - kr - kb), b]) * 255, 0, 255)

    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": w, "target_height": h})
    core.set_focal_point(w / 2, h / 2)
    assert core.export_aligned(core.output_folder) == 1
    out = core.output_folder / "0000.mp4"
    raw = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-frames:v", "1", "-f", "rawvideo", "-"],
                                       check=True, capture_output=True).stdout, np.uint8)
    y, u, v = (raw[:w * h].reshape(h, w), raw[w * h:w * h * 5 // 4].reshape(h // 2, w // 2),
               raw[w * h * 5 // 4:].reshape(h // 2, w // 2))
    preview = extract_video_frame(folder / "a.mp4", 0)[:, :, ::-1]
    for i, patch in enumerate(patches):
        x = (i * step + step // 2) // 2
        exported = [int(plane[row, col]) for plane, row, col in ((y, h // 2, 2 * x), (u, h // 4, x), (v, h // 4, x))]
        assert abs(preview[h // 2, 2 * x] - rgb(patch, full)).max() <= 1, patch
        assert abs(rgb(exported) - rgb(patch, full)).max() <= 1.5, (patch, exported)
        if not full and patch[1:] == (128, 128):
            assert exported == list(patch), "greys to the step"
    says = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=color_space,color_primaries,color_transfer",
                           "-of", "json", str(out)], capture_output=True, text=True).stdout
    assert json.loads(says)["streams"][0] == {"color_space": matrix, "color_transfer": "bt709", "color_primaries": "bt709"}


FINDER_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"   # what macOS gives an app opened from Finder


def test_homebrews_programs_are_found_in_an_app_opened_from_finder(tmp_path, monkeypatch):
    """ffmpeg was "not found on PATH" there. One that is on PATH stays the one used, and other systems keep their PATH."""
    folders = []
    for name in ("homebrew", "own"):
        folder = tmp_path / name
        folder.mkdir()
        folders.append(str(folder))
        for program in ("ffmpeg", "ffprobe"):
            (folder / program).write_text("#!/bin/sh\n", encoding="utf-8")
            (folder / program).chmod(0o755)
    homebrew, own = folders
    monkeypatch.setattr(aligner_core, "MAC_PROGRAM_FOLDERS", (homebrew,))
    sep = aligner_core.os.pathsep
    for system, before, after in (("darwin", FINDER_PATH, FINDER_PATH + sep + homebrew), ("darwin", own, own + sep + homebrew),
                                  ("darwin", homebrew + sep + own, homebrew + sep + own),
                                  ("win32", FINDER_PATH, FINDER_PATH), ("linux", FINDER_PATH, FINDER_PATH)):
        monkeypatch.setattr(aligner_core.sys, "platform", system)
        monkeypatch.setenv("PATH", before)
        aligner_core.add_mac_program_folders()
        assert aligner_core.os.environ["PATH"] == after, (system, before)
        if system == "darwin" and aligner_core.os.name == "posix":
            used = own if before == own else homebrew
            assert [shutil.which(p) for p in ("ffmpeg", "ffprobe")] == [f"{used}/ffmpeg", f"{used}/ffprobe"]


@pytest.mark.skipif(sys.platform != "darwin" or not any(Path(d, "ffmpeg").is_file() for d in aligner_core.MAC_PROGRAM_FOLDERS),
                    reason="needs a Mac with Homebrew's ffmpeg")
def test_check_setup_finds_ffmpeg_with_finders_path(tmp_path):
    """The engine itself, started with that PATH."""
    code = ("import json, api.app as a; print(json.dumps({c['id']: c['status'] for c in a.diagnostics()['checks']}));"
            "import aligner_core; print(aligner_core.ffmpeg_available())")
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True,
                         env={"PATH": FINDER_PATH, "HOME": str(tmp_path), "FPA_PREFS": str(tmp_path / "prefs.json")})
    assert out.returncode == 0, out.stderr
    checks, found = out.stdout.splitlines()
    assert found == "True" and {k: json.loads(checks)[k] for k in ("ffmpeg", "ffprobe", "libx264")} == dict.fromkeys(
        ("ffmpeg", "ffprobe", "libx264"), "ok")


def test_clip_pictures_of_older_versions_are_not_shown_again(mixed_folder, tmp_path):
    """0.8.2 left frames, thumbnails and previews of clips that are slightly too dark in the set's cache."""
    def make():
        return FocalPointAlignerCore({"input_folder": str(mixed_folder), "output_folder": str(tmp_path / "out"),
                                      "target_width": 64, "target_height": 48})

    core = make()
    clip = next(i for i in range(core.total_images) if core.is_video(i))
    name, work = core._cache_name(core.image_files[clip]), core.work_frame_for(clip)
    old = [core.cache_root / "frames" / f"{name}_d{n}.jpg" for n in range(3)]
    old += [core.thumb_folder / f"{name}_vd{work}.jpg"]
    old_preview = core.preview_cache_folder / f"{name}_landscape_0123456789ab.jpg"
    photo_thumb = Path(core.ensure_thumbnail(next(i for i in range(core.total_images) if not core.is_video(i))))
    for path in [*old, old_preview]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"dark")
    core = make()
    assert not [p.name for p in old if p.exists()]
    assert photo_thumb.is_file()
    shown = [Path(core.ensure_frame_jpeg(clip, 1)), Path(core.ensure_thumbnail(clip))]
    assert core.ensure_preview(clip)
    shown.append(core.preview_path(core.image_files[clip]))
    assert all(cv2.imread(str(p)) is not None for p in shown)
    assert not old_preview.exists()
    make()
    assert all(p.is_file() for p in shown), "the new ones are kept"


def test_the_names_of_clip_pictures_changed_with_their_colours(mixed_folder, tmp_path):
    """The names 0.8.2 gave them, worked out as it did: none may be used for the new colours."""
    core = FocalPointAlignerCore({"input_folder": str(mixed_folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 64, "target_height": 48})
    clip = next(i for i in range(core.total_images) if core.is_video(i))
    path, frame = core.image_files[clip], core.work_frame_for(clip)
    made_from = [64, 48, None, core.crop_scales.get(clip, aligner_core.DEFAULT_CROP_SCALE), False, False,
                 core.framing_for(clip), frame, core.place_at(clip, frame)]
    key = hashlib.sha256(json.dumps(made_from, default=str).encode("utf-8")).hexdigest()[:12]
    assert core.preview_path(path).name != f"{core._cache_name(path)}_landscape_{key}.jpg"
    assert core.frame_cache_path(path, 3).name != f"{core._cache_name(path)}_d3.jpg"
    assert core.thumb_path(path).name != f"{core._cache_name(path)}_vd{frame}.jpg"
