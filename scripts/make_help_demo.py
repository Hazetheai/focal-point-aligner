#!/usr/bin/env python3
"""Build a demo working directory for the Help screenshots (scripts/capture_help_screens.mjs).

Generated pictures only (a balloon at a different spot and size in each), so the shots carry
no third-party images and show what alignment does: the balloon ends up in the same place.

    ./venv/bin/python scripts/make_help_demo.py <out-dir>

Writes <out-dir>/prefs.json (point FPA_PREFS at it), <out-dir>/work (the working directory)
and <out-dir>/photos/* (the added folders). Safe to re-run: <out-dir> is replaced.

    ./venv/bin/python scripts/make_help_demo.py --samples <new-dir>

Only a set to try the app with (12 pictures and a clip), free to give away: it goes into the portable Windows zip.
"""

from __future__ import annotations

import json
import math
import random
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aligner_core import FocalPointAlignerCore, place_preset_crop_scale  # noqa: E402
from project import Project  # noqa: E402

TARGET = (1920, 1080)

SKIES = [
    ((120, 170, 230), (210, 230, 250)),   # day
    ((250, 160, 110), (255, 220, 170)),   # dusk
    ((90, 120, 200), (240, 190, 170)),    # dawn
    ((140, 190, 235), (235, 245, 255)),   # haze
]
STRIPES = [
    [(220, 60, 50), (250, 200, 60)],
    [(40, 110, 200), (240, 240, 240)],
    [(60, 160, 90), (250, 230, 120)],
    [(170, 70, 160), (250, 170, 60)],
]


def gradient(w, h, top, bottom):
    t = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    a = np.array(top, np.float32)[None, None, :]
    b = np.array(bottom, np.float32)[None, None, :]
    return np.repeat((a * (1 - t) + b * t), w, axis=1).astype(np.uint8)


def scene(w, h, sky, seed):
    rnd = random.Random(seed)
    img = Image.fromarray(gradient(w, h, *sky))
    clouds = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(clouds)
    for _ in range(5):
        cx, cy = rnd.uniform(0, w), rnd.uniform(0.05 * h, 0.5 * h)
        for _ in range(4):
            rx, ry = rnd.uniform(0.05, 0.12) * w, rnd.uniform(0.02, 0.05) * h
            ox, oy = rnd.uniform(-rx, rx), rnd.uniform(-ry, ry) * 0.5
            d.ellipse((cx + ox - rx, cy + oy - ry, cx + ox + rx, cy + oy + ry), fill=(255, 255, 255, 120))
    img.paste(clouds.filter(ImageFilter.GaussianBlur(w / 120)), (0, 0), clouds.filter(ImageFilter.GaussianBlur(w / 120)))
    d = ImageDraw.Draw(img)
    for layer, (base, shade) in enumerate([(0.72, (96, 140, 90)), (0.8, (70, 115, 70)), (0.9, (50, 90, 55))]):
        pts = [(0, h)]
        phase = rnd.uniform(0, 6.28)
        for x in range(0, w + 40, 40):
            y = h * base + math.sin(x / w * (3 + layer) + phase) * h * 0.04
            pts.append((x, y))
        pts.append((w, h))
        d.polygon(pts, fill=shade)
    return img


def balloon(img, cx, cy, r, colors):
    """Striped balloon centred on (cx, cy); returns the focal point (balloon centre)."""
    w, h = img.size
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).ellipse((cx - r, cy - r * 1.15, cx + r, cy + r * 1.05), fill=255)
    stripes = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stripes)
    n = 6
    for i in range(n):
        x0 = cx - r + 2 * r * i / n
        sd.rectangle((x0, cy - r * 1.2, x0 + 2 * r / n, cy + r * 1.1), fill=colors[i % 2] + (255,))
    layer.paste(stripes, (0, 0), mask)
    d = ImageDraw.Draw(layer)
    bw, bh = r * 0.32, r * 0.26
    top = cy + r * 1.35
    d.line((cx - r * 0.45, cy + r * 0.9, cx - bw / 2, top), fill=(60, 40, 30, 255), width=max(1, int(r / 40)))
    d.line((cx + r * 0.45, cy + r * 0.9, cx + bw / 2, top), fill=(60, 40, 30, 255), width=max(1, int(r / 40)))
    d.rectangle((cx - bw / 2, top, cx + bw / 2, top + bh), fill=(120, 80, 45, 255))
    shade = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(shade).ellipse((cx - r * 0.7, cy - r * 0.95, cx - r * 0.1, cy - r * 0.3), fill=(255, 255, 255, 70))
    layer = Image.alpha_composite(layer, shade.filter(ImageFilter.GaussianBlur(r / 8)))
    img.paste(layer, (0, 0), layer)
    return float(cx), float(cy)


PHOTOS = [
    # (w, h, balloon x/y as fraction, radius as fraction of min side)
    (1800, 1200, 0.30, 0.38, 0.12),
    (1200, 1600, 0.62, 0.30, 0.10),
    (2000, 1125, 0.78, 0.45, 0.16),
    (1500, 1500, 0.45, 0.55, 0.08),
    (1800, 1200, 0.18, 0.25, 0.20),
    (1600, 1067, 0.55, 0.40, 0.06),
    (1200, 1500, 0.40, 0.42, 0.14),
    (2000, 1333, 0.70, 0.30, 0.11),
    (1800, 1013, 0.35, 0.50, 0.09),
    (1400, 1050, 0.60, 0.35, 0.18),
    (1700, 1133, 0.50, 0.28, 0.13),
    (1600, 1200, 0.25, 0.45, 0.10),
]


def make_photos(folder: Path, offset: int, count: int, prefix: str) -> dict[str, tuple[float, float]]:
    folder.mkdir(parents=True, exist_ok=True)
    focals = {}
    for i in range(count):
        w, h, fx, fy, fr = PHOTOS[(i + offset) % len(PHOTOS)]
        img = scene(w, h, SKIES[(i + offset) % len(SKIES)], seed=i + offset * 31)
        focal = balloon(img, fx * w, fy * h, fr * min(w, h), STRIPES[(i + offset) % len(STRIPES)])
        name = f"{prefix}-{i + 1:02d}.jpg"
        img.save(folder / name, quality=90)
        focals[name] = focal
    return focals


def make_video(path: Path, frames=90, size=(1280, 720)) -> list[tuple[int, float, float]]:
    """A balloon drifting up and across; returns (frame, x, y) of its centre at 0, middle, end."""
    if not shutil.which("ffmpeg"):
        return []
    w, h = size
    bg = scene(w, h, SKIES[0], seed=99)
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
         "-r", "30", "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
        stdin=subprocess.PIPE,
    )
    track = []
    for f in range(frames):
        t = f / (frames - 1)
        x, y = w * (0.2 + 0.6 * t), h * (0.62 - 0.3 * t)
        img = bg.copy()
        balloon(img, x, y, h * 0.12, STRIPES[1])
        proc.stdin.write(img.tobytes())
        track.append((f, x, y))
    proc.stdin.close()
    proc.wait()
    return [track[0], track[frames // 2], track[-1]]


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--samples":
        folder = Path(sys.argv[2])
        make_photos(folder, 0, 12, "balloon")
        if not make_video(folder / "drift.mp4"):
            print("ffmpeg is missing: made without the clip")
        return 0
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    out = Path(sys.argv[1]).resolve()
    if out.exists():
        shutil.rmtree(out)
    work = out / "work"
    work.mkdir(parents=True)
    photos = out / "photos"

    balloons = make_photos(photos / "balloons", 0, 12, "balloon")
    track = make_video(photos / "balloons" / "drift.mp4")
    festival = make_photos(photos / "festival", 5, 8, "festival")
    make_photos(photos / "spring-trip", 3, 6, "trip")

    proj = Project(work)
    proj.add_sources([str(photos / "balloons"), str(photos / "festival"), str(photos / "spring-trip")])

    # balloons: in progress (focal on most pictures, one in Place, the clip keyframed)
    core = FocalPointAlignerCore(proj.core_config("balloons", *TARGET))
    names = [p.name for p in core.image_files]
    for idx, name in enumerate(names):
        core.navigate_to(idx)
        if name in balloons and idx not in (9, 11):
            fx, fy = balloons[name]
            core.set_focal_point(fx, fy, crop_scale=1.0)
            core.confirm_and_save()
        elif name == "drift.mp4" and track:
            for frame, x, y in track:
                core.set_focal_point(x, y, crop_scale=1.0, keyframe_frame=frame)
            core.set_video_range(idx, work_frame=62)
            core.confirm_and_save()
    place_name = "balloon-04.jpg"
    if place_name in names:
        idx = names.index(place_name)
        core.navigate_to(idx)
        w, h = core.image_dimensions.get(idx) or Image.open(core.image_files[idx]).size
        cs = place_preset_crop_scale("fit", w, h, *TARGET)
        fx, fy = balloons[place_name]
        core.set_focal_point(fx, fy, crop_scale=cs, framing="place", place_x=0.5, place_y=0.5)
        core.confirm_and_save()
    core.navigate_to(0)
    core.save_focal_points()

    # festival: done and exported
    core = FocalPointAlignerCore(proj.core_config("festival", *TARGET))
    for idx, img in enumerate(core.image_files):
        core.navigate_to(idx)
        fx, fy = festival[img.name]
        core.set_focal_point(fx, fy, crop_scale=1.0)
        core.confirm_and_save()
    core.save_focal_points()
    core.export_aligned(Path(proj.core_config("festival", *TARGET)["output_folder"]))

    prefs = {
        "workdir": str(work),
        "recent_workdirs": [str(work)],
        "target_width": TARGET[0],
        "target_height": TARGET[1],
        "montage_index": "",
    }
    (out / "prefs.json").write_text(json.dumps(prefs, indent=2), encoding="utf-8")
    print(out / "prefs.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
