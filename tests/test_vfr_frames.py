"""Frame n means the n-th decoded frame, also on variable-frame-rate clips.

OpenCV's CAP_PROP_POS_FRAMES seek turns n into a time with the average rate and
lands several frames off on VFR files (phone recordings). These tests build a
VFR clip whose frames each carry their index as a grey level, then check the
single-frame reader, the in-order iterator and the aligned MP4 export.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from aligner_core import (
    FocalPointAlignerCore,
    extract_video_frame,
    ffmpeg_available,
    iter_video_frames,
    iter_video_frames_ffmpeg,
    probe_video_meta,
    video_frame_times,
)

pytestmark = pytest.mark.skipif(
    not (ffmpeg_available() and shutil.which("ffprobe")),
    reason="ffmpeg/ffprobe not installed",
)

N_FRAMES = 120
W, H = 64, 48


def _pattern(i: int):
    """Two flat halves: ones digit on the left, tens digit on the right."""
    img = np.zeros((H, W, 3), dtype=np.uint8)
    img[:, : W // 2] = 20 + (i % 10) * 22
    img[:, W // 2:] = 20 + (i // 10) * 18
    return img


def _make_vfr_clip(path: Path):
    """120 frames: 0..39 at 5 fps, 40..119 at 25 fps (PNG input timestamps are 1/25 s)."""
    frames_dir = path.parent / "src_frames"
    frames_dir.mkdir()
    for i in range(N_FRAMES):
        cv2.imwrite(str(frames_dir / f"{i:04d}.png"), _pattern(i))
    # A concat list with per-frame durations gives each frame its own timestamp;
    # passthrough keeps them (VFR).
    lines = ["ffconcat version 1.0"]
    for i in range(N_FRAMES):
        lines += [f"file '{i:04d}.png'", f"duration {0.2 if i < 40 else 0.04}"]
    lines.append(f"file '{N_FRAMES - 1:04d}.png'")  # concat drops the last duration
    listing = frames_dir / "list.ffconcat"
    listing.write_text("\n".join(lines) + "\n")
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(listing),
        "-fps_mode", "passthrough", "-frames:v", str(N_FRAMES),
        "-enc_time_base", "1:1000", "-video_track_timescale", "1000",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "30", "-bf", "2",
        "-crf", "10",
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def _sig(frame):
    return cv2.resize(frame, (8, 6), interpolation=cv2.INTER_AREA).astype(np.int32)


def _sequential(path: Path):
    """Ground truth: every frame decoded in order from the start."""
    cap = cv2.VideoCapture(str(path))
    sigs = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        sigs.append(_sig(f))
    cap.release()
    return sigs


@pytest.fixture(scope="module")
def vfr_clip(tmp_path_factory):
    d = tmp_path_factory.mktemp("vfr")
    clip = d / "clip.mp4"
    _make_vfr_clip(clip)
    return clip


@pytest.fixture(scope="module")
def truth(vfr_clip):
    return _sequential(vfr_clip)


@pytest.fixture
def index_of(truth):
    def _index(frame) -> int:
        s = _sig(frame)
        return int(np.argmin([np.abs(t - s).sum() for t in truth]))
    return _index


def test_clip_is_really_vfr(vfr_clip, truth, index_of):
    times = video_frame_times(vfr_clip)
    assert times is not None and len(times) == len(truth) >= N_FRAMES - 2
    gaps = np.diff(times)
    assert gaps.max() > 3 * gaps.min()
    # The naive seek this replaces is wrong somewhere on this clip.
    wrong = 0
    cap = cv2.VideoCapture(str(vfr_clip))
    for n in (60, 80, 100):
        cap.set(cv2.CAP_PROP_POS_FRAMES, n)
        ok, f = cap.read()
        if ok and index_of(f) != n:
            wrong += 1
    cap.release()
    assert wrong > 0, "fixture no longer exercises the OpenCV seek bug"


def test_fps_is_average_rate(vfr_clip, truth):
    meta = probe_video_meta(vfr_clip)
    times = video_frame_times(vfr_clip)
    avg = (len(times) - 1) / (times[-1] - times[0])
    assert meta["frame_count"] == len(truth)
    assert abs(meta["fps"] - avg) / avg < 0.1


@pytest.mark.parametrize("n", [0, 1, 38, 39, 40, 41, 60, 77, 100, 117])
def test_extract_frame_is_decode_index(vfr_clip, index_of, n):
    frame = extract_video_frame(vfr_clip, n)
    assert frame is not None
    assert index_of(frame) == n


def test_iter_frames_in_order(vfr_clip, index_of):
    got = [(index_of(f), i) for i, f in iter_video_frames(vfr_clip, 37, 90)]
    assert [g for g, _ in got] == list(range(37, 91))
    assert [i for _, i in got] == list(range(37, 91))


def test_ffmpeg_pipe_is_decode_index(vfr_clip, index_of):
    got = [index_of(f) for f in iter_video_frames_ffmpeg(vfr_clip, 55, 70)]
    assert got == list(range(55, 71))


def test_export_frame_k_is_in_plus_k(vfr_clip, index_of, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    shutil.copy(vfr_clip, src / "clip.mp4")
    out = tmp_path / "out"
    core = FocalPointAlignerCore({
        "input_folder": str(src),
        "output_folder": str(out),
        "target_width": W,
        "target_height": H,
    })
    core.navigate_to(0)
    core.set_focal_point(W / 2, H / 2)
    core.set_video_range(0, in_frame=50, out_frame=95)
    assert core.export_aligned(out, orientation="landscape") >= 1
    mp4 = out / "0000.mp4"
    assert mp4.is_file()
    cap = cv2.VideoCapture(str(mp4))
    seen = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        seen.append(index_of(f))
    cap.release()
    assert seen == list(range(50, 96))
